"""HTML page routes for analysis task monitor and report redirect."""

from __future__ import annotations

from flask import Blueprint, abort, redirect, render_template, request, send_file, session, url_for

from web.accounts.viewer import owned_job
from web.http.auth import csrf_token, login_required
from web.read_models.job_artifacts import fastp_html_file, pipeline_directories
from web.read_models.job_presentation import job_page_model
from web.infra.pg import connection


def register_routes(bp: Blueprint) -> None:
    @bp.get("/jobs/<job_id>", endpoint="job_page")
    @login_required
    def job_page(job_id):
        row = owned_job(job_id)
        tab = request.args.get("tab", "results")
        if tab not in ("results", "details"):
            tab = "results"
        length_scope = request.args.get("scope", "")
        page = job_page_model(connection, row)
        return render_template(
            "job.html",
            username=session["username"],
            csrf_token=csrf_token(),
            tab=tab,
            length_scope=length_scope,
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
        scope = request.args.get("scope", "")
        if scope:
            return redirect(url_for("job_page", job_id=job_id, tab="results", scope=scope))
        return redirect(url_for("job_page", job_id=job_id, tab="results"))
