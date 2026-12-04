"""Job submit, monitor, and download HTTP handlers."""

from __future__ import annotations

import errno
import uuid
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.utils import secure_filename

from scripts.resource_budget import read_runtime_limits
from web.cancel import CANCELLABLE_STATUSES
from web.analysis_task_intake import (
    AnalysisIntakeError,
    commit_rerun_analysis,
    create_analysis_task,
    parse_assembler_order,
    parse_sample_name,
    parse_spades_options,
)
from web.errors import (
    PARAMETER_THREADS,
    RESOURCE_START,
    parameter_message,
)
from web.job_artifacts import (
    assembly_result_relative_path,
    fastp_html_file,
    pipeline_directories,
    resolve_output_file,
)
from web.job_presentation import job_detail, job_report_model
from web.job_serialize import ASSEMBLERS, data_file, serialize_job
from web.notices import note_job
from web.pg import DatabaseError, execute
from web.report_io import send_regular_report, store_report_files
from web.reports import report_tsv, selected_assemblers
from web.step_read_model import job_step_view
from web.storage_paths import append_job_log, contained_path


def register_routes(bp: Blueprint, hooks) -> None:
    login_required = hooks.login_required
    require_csrf = hooks.require_csrf
    fail = hooks.fail
    storage_error = hooks.storage_error
    upload_value_error = hooks.upload_value_error
    csrf_token = hooks.csrf_token
    connection = hooks.connection
    owned_job = hooks.owned_job
    require_completed_upload = hooks.require_completed_upload
    path_fields = hooks.PATH_FIELDS

    def rerun_response(payload: dict, status_code: int):
        wants_json = bool(request.headers.get("X-CSRF-Token")) or (
            "application/json" in request.headers.get("Accept", "")
        )
        if wants_json:
            return jsonify(payload), status_code
        if status_code >= 400:
            flash(payload.get("error") or "不能重新分析。")
        else:
            flash("已重新分析。新任务已排队，原来的结果还在。")
        return redirect(url_for("job_history"))

    @bp.post("/api/jobs", endpoint="create_job")
    @login_required
    def create_job():
        require_csrf()
        if "threads" in request.values or "memory" in request.values:
            return fail("parameter_invalid", PARAMETER_THREADS, 400)
        if path_fields.intersection(request.form) or path_fields.intersection(request.args):
            return fail("path_rejected", "不能通过请求指定服务器路径。", 400)
        try:
            assembler_list = parse_assembler_order(
                request.form.getlist("assembler"),
                request.form.get("assembler_order", "[]"),
                allowed=ASSEMBLERS,
            )
            threads = read_runtime_limits()["method_threads"]
            sample = parse_sample_name(request.form.get("sample", "sample"))
            from web.sample_profile import parse_batch_note, parse_sample_profile

            sample_profile = parse_sample_profile(request.form)
            batch_note = parse_batch_note(request.form)
            kmers_text, spades_careful = parse_spades_options(
                assembler_list,
                request.form.get("spades_kmers", ""),
                bool(request.form.get("spades_careful")),
            )
        except AnalysisIntakeError as error:
            return fail(error.code, error.message, error.status)
        except ValueError as error:
            return fail("parameter_invalid", parameter_message(str(error)), 400)
        except (OSError, RuntimeError):
            current_app.logger.exception("Could not read CPU allocation")
            return fail("resource_unavailable", RESOURCE_START, 503)

        r1_session = request.form.get("r1_session", "").strip()
        r2_session = request.form.get("r2_session", "").strip()
        claimed = None
        upload_files = None
        if r1_session or r2_session:
            if not r1_session or not r2_session or r1_session == r2_session:
                return fail(
                    "fastq_invalid",
                    "FASTQ 格式错误。R1 和 R2 必须是两个不同的已完成上传。",
                    400,
                )
            try:
                claimed = (
                    require_completed_upload(r1_session),
                    require_completed_upload(r2_session),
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
        else:
            upload_files = (request.files.get("r1"), request.files.get("r2"))

        try:
            job_id = create_analysis_task(
                connection=connection,
                owner=session["username"],
                sample=sample,
                assembler_list=assembler_list,
                threads=threads,
                kmers_text=kmers_text,
                spades_careful=spades_careful,
                sample_profile=sample_profile,
                batch_label=batch_note["batch_label"],
                platform=batch_note["platform"],
                claimed=claimed,
                upload_files=upload_files,
                config=current_app.config,
            )
        except AnalysisIntakeError as error:
            if error.code == "storage_error":
                return storage_error(OSError(error.message), error.message)
            if error.code == "upload_value":
                return upload_value_error(ValueError(error.message))
            return fail(error.code, error.message, error.status)
        except DatabaseError:
            raise
        return jsonify(job={"id": job_id, "status": "queued"}), 202

    @bp.post("/api/jobs/<job_id>/cancel", endpoint="cancel_job")
    @login_required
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
            from web.cancel import request_cancel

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

    @bp.post("/api/jobs/<job_id>/delete", endpoint="delete_job")
    @login_required
    def delete_job(job_id):
        require_csrf()
        row = owned_job(job_id)
        if row["status"] in CANCELLABLE_STATUSES:
            try:
                from web.cancel import request_cancel

                outcome = request_cancel(job_id, owner=row["owner"])
            except Exception:
                current_app.logger.exception("Stop before delete failed for job %s", job_id)
                return fail("delete_blocked", "分析还在跑，任务没有删除。", 503)
            if outcome.status is None:
                abort(404)
            if not outcome.stopped:
                return fail("delete_blocked", "分析容器没有停下来，任务没有删除。", 503)
        try:
            from web.job_delete import remove_owned_job

            remove_owned_job(row, Path(current_app.config["DATA_ROOT"]))
        except LookupError:
            abort(404)
        except Exception:
            current_app.logger.exception("Delete failed for job %s", job_id)
            return fail("delete_failed", "任务没有删除，请稍后重试。", 500)
        return jsonify(deleted=job_id)

    @bp.get("/jobs/<job_id>", endpoint="job_page")
    @login_required
    def job_page(job_id):
        row = owned_job(job_id)
        step_view = job_step_view(row)
        tab = request.args.get("tab", "results")
        if tab not in ("results", "details"):
            tab = "results"
        return render_template(
            "job.html",
            username=session["username"],
            csrf_token=csrf_token(),
            job=serialize_job(row),
            work_items=step_view["work_items"],
            progress=step_view["progress"],
            detail=job_detail(connection, row, step_view),
            tab=tab,
        )

    @bp.get("/api/jobs/<job_id>", endpoint="job_status")
    @login_required
    def job_status(job_id):
        row = owned_job(job_id)
        view = (request.args.get("view") or "details").strip().lower()
        if view not in ("details", "results"):
            view = "details"
        job = serialize_job(row)
        step_view = job_step_view(row)
        job["progress"] = step_view["progress"]
        if view == "details":
            job["work_items"] = step_view["work_items"]
            job["detail"] = job_detail(connection, row, step_view)
        else:
            job["work_items"] = []
            job["detail"] = None
        return jsonify(job=job)

    @bp.get("/jobs/<job_id>/fastp.html", endpoint="fastp_html")
    @login_required
    def fastp_html(job_id):
        row = owned_job(job_id)
        path = fastp_html_file(pipeline_directories(row["output_dir"]))
        if path is None:
            abort(404)
        response = send_file(path, mimetype="text/html; charset=utf-8", as_attachment=False)
        response.headers["X-Fastp-Report"] = "1"
        response.headers["Content-Disposition"] = "inline"
        return response

    @bp.get("/jobs/<job_id>/report", endpoint="job_report")
    @login_required
    def job_report(job_id):
        owned_job(job_id)
        return redirect(url_for("job_page", job_id=job_id, tab="results"))

    @bp.get("/api/jobs/<job_id>/reports/<kind>", endpoint="download_job_report")
    @login_required
    def download_job_report(job_id, kind):
        if kind not in ("html", "tsv"):
            abort(404)
        row = owned_job(job_id)
        report = job_report_model(connection, row)
        if report is None:
            abort(404, description="这份任务还没有可导出的结果。")
        html = render_template(
            "report_document.html",
            report=report,
            job=serialize_job(row),
            fastp_html=fastp_html_file(pipeline_directories(row["output_dir"])) is not None,
        )
        try:
            html_path, tsv_path = store_report_files(row["id"], html, report_tsv(report))
        except OSError as error:
            if getattr(error, "errno", None) in (errno.ELOOP, errno.EPERM):
                abort(404)
            return storage_error(error, "Could not store job report")
        path = html_path if kind == "html" else tsv_path
        suffix = "html" if kind == "html" else "tsv"
        mimetype = "text/html; charset=utf-8" if kind == "html" else "text/plain; charset=utf-8"
        return send_regular_report(
            path,
            download_name="assembly-report-{}.{}".format(row["id"][:8], suffix),
            mimetype=mimetype,
        )

    @bp.get("/api/jobs/<job_id>/log", endpoint="job_log")
    @login_required
    def job_log(job_id):
        row = owned_job(job_id)
        try:
            offset = max(0, int(request.args.get("offset", "0")))
        except ValueError:
            return fail("parameter_invalid", parameter_message("日志偏移必须是非负整数。"), 400)
        log_path = data_file(row["log_path"])
        if log_path is None:
            return jsonify(text="", offset=0, status=row["status"])
        with log_path.open("rb") as log_file:
            log_file.seek(min(offset, log_path.stat().st_size))
            chunk = log_file.read(128 * 1024)
            next_offset = log_file.tell()
        return jsonify(
            text=chunk.decode("utf-8", errors="replace"),
            offset=next_offset,
            status=row["status"],
        )

    @bp.get("/api/jobs/<job_id>/log/download", endpoint="download_job_log")
    @login_required
    def download_job_log(job_id):
        row = owned_job(job_id)
        log_path = data_file(row["log_path"])
        if log_path is None:
            abort(404, description="Job log is not available")
        return send_file(
            log_path,
            as_attachment=True,
            download_name="{}-{}.log".format(row["sample"], job_id[:8]),
            mimetype="text/plain; charset=utf-8",
        )

    @bp.get("/api/jobs/<job_id>/download", endpoint="download_job")
    @login_required
    def download_job(job_id):
        row = owned_job(job_id)
        if not row["archive_path"]:
            abort(409, description="Results are not ready for download")
        archive = data_file(row["archive_path"])
        if archive is None:
            abort(404)
        return send_file(
            archive,
            as_attachment=True,
            download_name="assembly-{}.tar.gz".format(job_id),
            mimetype="application/gzip",
        )

    @bp.get("/api/jobs/<job_id>/files", endpoint="download_job_file")
    @login_required
    def download_job_file(job_id):
        row = owned_job(job_id)
        path = resolve_output_file(row["output_dir"], request.args.get("name", ""))
        download_name = secure_filename(path.name) or "result"
        return send_file(
            path,
            as_attachment=True,
            download_name=download_name,
            mimetype="application/octet-stream",
        )

    @bp.get(
        "/api/jobs/<job_id>/assemblies/<assembler>/<scope>/download",
        endpoint="download_assembly_result",
    )
    @login_required
    def download_assembly_result(job_id, assembler, scope):
        row = owned_job(job_id)
        relative = assembly_result_relative_path(assembler, scope)
        if relative is None or assembler not in (
            selected_assemblers(row["assemblers"]) or []
        ):
            abort(404)
        path = resolve_output_file(row["output_dir"], relative)
        sample = secure_filename(row["sample"]) or job_id[:8]
        filename = relative.rsplit("/", 1)[-1]
        return send_file(
            path,
            as_attachment=True,
            download_name="{}-{}-{}-{}".format(sample, assembler, scope, filename),
            mimetype="text/plain; charset=utf-8",
        )

    @bp.post("/api/jobs/<job_id>/rerun", endpoint="rerun_job")
    @login_required
    def rerun_job(job_id):
        require_csrf()
        row = owned_job(job_id)
        if row["owner"] != session["username"]:
            return rerun_response({"error": "只能重新分析自己账号下的任务。"}, 403)
        from web.ownership import can_rerun_job

        if not can_rerun_job(row, session["username"]):
            return rerun_response({"error": "原来的测序文件已经不在，不能重新分析。"}, 409)
        try:
            threads = read_runtime_limits()["method_threads"]
        except (OSError, RuntimeError, ValueError):
            current_app.logger.exception("Could not read CPU allocation")
            return rerun_response({"error": RESOURCE_START}, 503)
        try:
            new_id = commit_rerun_analysis(
                connection=connection,
                source_row=row,
                owner=session["username"],
                threads=threads,
                jobs_root=current_app.config["JOBS_ROOT"],
                temp_root=current_app.config["TEMP_ROOT"],
            )
        except AnalysisIntakeError as error:
            return rerun_response({"error": error.message}, error.status)
        except DatabaseError:
            raise
        return rerun_response(
            {"job": {"id": new_id, "status": "queued", "rerun_of": row["id"]}},
            202,
        )