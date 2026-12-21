"""JSON API routes for analysis tasks."""

from __future__ import annotations

import errno
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    jsonify,
    render_template,
    request,
    send_file,
)
from werkzeug.utils import secure_filename

from web.accounts.viewer import owned_job
from web.http.auth import login_required, require_csrf
from web.http.errors import fail, storage_error
from web.http import job_commands
from web.http.messages import parameter_message
from web.read_models.job_artifacts import (
    assembly_result_relative_path,
    fastp_html_file,
    pipeline_directories,
    resolve_output_file,
)
from web.read_models.job_presentation import job_monitor_payload, job_report_model
from web.read_models.job_serialize import data_file, serialize_job
from web.read_models.report_io import send_regular_report, store_report_files
from web.read_models.reports import report_tsv, selected_assemblers
from web.infra.pg import connection


def _output_file_or_abort(output_dir, name):
    try:
        return resolve_output_file(output_dir, name)
    except ValueError as error:
        abort(400, description=str(error))
    except LookupError:
        abort(404)


def register_routes(bp: Blueprint) -> None:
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
        path = _output_file_or_abort(row["output_dir"], relative)
        sample = secure_filename(row["sample"]) or job_id[:8]
        filename = relative.rsplit("/", 1)[-1]
        return send_file(
            path,
            as_attachment=True,
            download_name="{}-{}-{}-{}".format(sample, assembler, scope, filename),
            mimetype="text/plain; charset=utf-8",
        )

    @bp.post("/api/jobs", endpoint="create_job")
    @login_required
    def create_job():
        return job_commands.create_job()

    @bp.post("/api/jobs/<job_id>/cancel", endpoint="cancel_job")
    @login_required
    def cancel_job(job_id):
        return job_commands.cancel_job(job_id)

    @bp.post("/api/jobs/<job_id>/delete", endpoint="delete_job")
    @login_required
    def delete_job(job_id):
        return job_commands.delete_job(job_id)

    @bp.get("/api/jobs/<job_id>", endpoint="job_status")
    @login_required
    def job_status(job_id):
        row = owned_job(job_id)
        view = (request.args.get("view") or "details").strip().lower()
        if view not in ("details", "results"):
            view = "details"
        return jsonify(job=job_monitor_payload(connection, row, view=view))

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
        try:
            return send_regular_report(
                path,
                download_name="assembly-report-{}.{}".format(row["id"][:8], suffix),
                mimetype=mimetype,
            )
        except LookupError:
            abort(404)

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
        path = _output_file_or_abort(row["output_dir"], request.args.get("name", ""))
        download_name = secure_filename(path.name) or "result"
        return send_file(
            path,
            as_attachment=True,
            download_name=download_name,
            mimetype="application/octet-stream",
        )

    @bp.post("/api/jobs/<job_id>/rerun", endpoint="rerun_job")
    @login_required
    def rerun_job(job_id):
        return job_commands.rerun_job(job_id)
