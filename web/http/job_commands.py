"""HTTP command helpers for analysis-task mutations (create/cancel/delete/rerun)."""

from __future__ import annotations

import uuid
from pathlib import Path

from flask import (
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    request,
    session,
    url_for,
)

from scripts.resource_budget import read_runtime_limits
from web.accounts.notices import note_job
from web.accounts.viewer import owned_job
from web.http.auth import require_csrf
from web.http.errors import fail, storage_error, upload_value_error
from web.http.messages import PARAMETER_THREADS, RESOURCE_START, parameter_message
from web.http.path_fields import PATH_FIELDS
from web.infra.pg import DatabaseError, connection, execute
from web.infra.storage_paths import append_job_log, contained_path
from web.intake.analysis_task_intake import (
    AnalysisIntakeError,
    commit_rerun_analysis,
    create_analysis_task_from_form,
)
from web.intake.upload_access import require_completed_upload
from web.read_models.job_artifacts import inputs_ready
from web.read_models.job_serialize import ASSEMBLERS, serialize_job
from web.tasks.task_cancel import CANCELLABLE_STATUSES


def rerun_error(code: str, message: str) -> dict:
    return {"code": code, "message": message, "error": message}


def rerun_response(payload: dict, status_code: int):
    wants_json = bool(request.headers.get("X-CSRF-Token")) or (
        "application/json" in request.headers.get("Accept", "")
    )
    if wants_json:
        return jsonify(payload), status_code
    if status_code >= 400:
        flash(payload.get("error") or "不能重新分析。请确认任务属于当前账号且测序文件仍在。")
    else:
        flash("已重新分析。新任务已排队，原来的结果还在。")
    return redirect(url_for("job_history"))

def create_job():
    require_csrf()
    if "threads" in request.values or "memory" in request.values:
        return fail("parameter_invalid", PARAMETER_THREADS, 400)
    if PATH_FIELDS.intersection(request.form) or PATH_FIELDS.intersection(request.args):
        return fail("path_rejected", "不能通过请求指定服务器路径。", 400)
    try:
        threads = read_runtime_limits()["method_threads"]
    except (OSError, RuntimeError):
        current_app.logger.exception("Could not read CPU allocation")
        return fail("resource_unavailable", RESOURCE_START, 503)

    r1_session = request.form.get("r1_session", "").strip()
    r2_session = request.form.get("r2_session", "").strip()
    claimed = None
    if r1_session or r2_session:
        if not r1_session or not r2_session or r1_session == r2_session:
            return fail(
                "fastq_invalid",
                "FASTQ 格式错误。R1 和 R2 必须是两个不同的已完成上传。",
                400,
            )
        try:
            claimed = (
                require_completed_upload(
                    r1_session,
                    owner=session["username"],
                    validated_root=Path(current_app.config["UPLOAD_VALIDATED"]),
                ),
                require_completed_upload(
                    r2_session,
                    owner=session["username"],
                    validated_root=Path(current_app.config["UPLOAD_VALIDATED"]),
                ),
            )
        except LookupError:
            return fail("not_found", "找不到对应的上传。", 404)
        except ValueError as error:
            return upload_value_error(error)
        if Path(claimed[0]["assembled_path"]).resolve() == Path(
            claimed[1]["assembled_path"]
        ).resolve():
            return fail(
                "fastq_invalid",
                "FASTQ 格式错误。R1 和 R2 必须是两个不同的已完成上传。",
                400,
            )

    idempotency_key = (
        request.headers.get("Idempotency-Key")
        or request.form.get("idempotency_key")
        or ""
    ).strip() or None
    try:
        accepted = create_analysis_task_from_form(
            connection=connection,
            owner=session["username"],
            form=request.form,
            claimed=claimed,
            config=current_app.config,
            allowed_assemblers=ASSEMBLERS,
            threads=threads,
            idempotency_key=idempotency_key,
        )
    except AnalysisIntakeError as error:
        if error.code == "storage_error":
            return storage_error(OSError(error.message), error.message)
        if error.code == "upload_value":
            return upload_value_error(ValueError(error.message))
        return fail(error.code, error.message, error.status)
    except ValueError as error:
        return fail("parameter_invalid", parameter_message(str(error)), 400)
    except DatabaseError:
        raise
    return jsonify(accepted.as_api_dict()), 202

def cancel_job(job_id):
    require_csrf()
    try:
        uuid.UUID(job_id)
    except ValueError:
        abort(404)
    row = owned_job(job_id)
    owner = row["owner"]
    if row["status"] in ("succeeded", "partial_success", "failed", "cancelled"):
        return fail("cancel_rejected", "这个任务已经不能取消。", 409)
    # PostgreSQL is authoritative: request_cancel locks the job row, moves it to
    # cancelling, stops tool containers, and only then marks it cancelled.
    try:
        from web.tasks.task_cancel import request_cancel

        outcome = request_cancel(job_id, owner=owner)
    except Exception:
        current_app.logger.exception("Cancel failed for job %s", job_id)
        return fail("cancel_failed", "取消请求没有成功，请稍后重试。", 500)
    if outcome.status is None:
        abort(404)
    if not outcome.accepted:
        return fail("cancel_rejected", "这个任务已经不能取消。", 409)
    with connection() as db:
        fresh = execute(
            db,
            "SELECT * FROM jobs WHERE id = %s AND owner = %s",
            (job_id, owner),
        ).fetchone()
        if (
            fresh is not None
            and outcome.notice_kind
            and outcome.owner
            and outcome.sample is not None
        ):
            note_job(
                db,
                outcome.owner,
                outcome.sample,
                job_id,
                outcome.notice_kind,
            )
    if fresh is None:
        abort(404)
    if fresh["status"] == "cancelled":
        try:
            append_job_log(
                contained_path(current_app.config["DATA_ROOT"], fresh["log_path"]),
                "STATUS: cancelled",
            )
        except ValueError:
            pass
    if not outcome.stopped:
        message = "已请求取消，但分析容器没有停止，任务保持“取消中”。请稍后重试取消。"
        return (
            jsonify(
                code="cancel_incomplete",
                message=message,
                error=message,
                job=serialize_job(fresh),
            ),
            503,
        )
    status_code = 200 if outcome.previous_status == "queued" else 202
    return jsonify(job=serialize_job(fresh)), status_code

def delete_job(job_id):
    require_csrf()
    row = owned_job(job_id)
    if row["status"] in CANCELLABLE_STATUSES:
        try:
            from web.tasks.task_cancel import request_cancel

            outcome = request_cancel(job_id, owner=row["owner"])
        except Exception:
            current_app.logger.exception("Stop before delete failed for job %s", job_id)
            return fail("delete_blocked", "分析还在跑，任务没有删除。", 503)
        if outcome.status is None:
            abort(404)
        if not outcome.stopped:
            return fail("delete_blocked", "分析容器没有停下来，任务没有删除。", 503)
    try:
        from web.tasks.job_delete import remove_owned_job

        remove_owned_job(row, Path(current_app.config["DATA_ROOT"]))
    except LookupError:
        abort(404)
    except Exception:
        current_app.logger.exception("Delete failed for job %s", job_id)
        return fail("delete_failed", "任务没有删除，请稍后重试。", 500)
    return jsonify(deleted=job_id)

def rerun_job(job_id):
    require_csrf()
    row = owned_job(job_id)
    if row["owner"] != session["username"]:
        return rerun_response(
            rerun_error("forbidden", "只能重新分析自己账号下的任务。"), 403
        )
    from web.accounts.viewer import current_viewer

    if not (current_viewer().can_rerun(row) and inputs_ready(row)):
        return rerun_response(
            rerun_error("not_found", "原来的测序文件已经不在，不能重新分析。请重新上传 FASTQ 后提交新任务。"), 409
        )
    try:
        threads = read_runtime_limits()["method_threads"]
    except (OSError, RuntimeError, ValueError):
        current_app.logger.exception("Could not read CPU allocation")
        return rerun_response(rerun_error("resource_unavailable", RESOURCE_START), 503)
    try:
        accepted = commit_rerun_analysis(
            connection=connection,
            source_row=row,
            owner=session["username"],
            threads=threads,
            jobs_root=current_app.config["JOBS_ROOT"],
            temp_root=current_app.config["TEMP_ROOT"],
            data_root=Path(current_app.config["DATA_ROOT"]),
        )
    except AnalysisIntakeError as error:
        return rerun_response(rerun_error(error.code, error.message), error.status)
    except DatabaseError:
        raise
    payload = accepted.as_api_dict()
    payload["job"]["rerun_of"] = row["id"]
    return rerun_response(payload, 202)


