"""HTML page routes."""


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

from web.http.auth import csrf_token, login_required, require_csrf
from web.http.errors import fail, storage_error, upload_value_error
from web.http.path_fields import PATH_FIELDS
from web.intake.upload_access import require_completed_upload
from web.accounts.viewer import owned_job

from scripts.resource_budget import read_runtime_limits
from web.tasks.task_cancel import CANCELLABLE_STATUSES
from web.intake.analysis_task_intake import (
    AnalysisIntakeError,
    commit_rerun_analysis,
    create_analysis_task_from_form,
)
from web.http.messages import (
    PARAMETER_THREADS,
    RESOURCE_START,
    parameter_message,
)
from web.read_models.job_artifacts import (
    inputs_ready,
    assembly_result_relative_path,
    fastp_html_file,
    pipeline_directories,
    resolve_output_file,
)
from web.read_models.job_presentation import job_monitor_payload, job_page_model, job_report_model
from web.read_models.job_serialize import ASSEMBLERS, data_file, serialize_job
from web.accounts.notices import note_job
from web.infra.pg import DatabaseError, connection, execute
from web.read_models.report_io import send_regular_report, store_report_files
from web.read_models.reports import report_tsv, selected_assemblers
from web.infra.storage_paths import append_job_log, contained_path


def register_routes(bp: Blueprint) -> None:
    def rerun_error(code: str, message: str) -> dict:
        return {"code": code, "message": message, "error": message}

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

    @bp.get("/jobs/<job_id>", endpoint="job_page")
    @login_required
    def job_page(job_id):
        row = owned_job(job_id)
        tab = request.args.get("tab", "results")
        if tab not in ("results", "details"):
            tab = "results"
        page = job_page_model(connection, row)
        return render_template(
            "job.html",
            username=session["username"],
            csrf_token=csrf_token(),
            tab=tab,
            **page,
        )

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
