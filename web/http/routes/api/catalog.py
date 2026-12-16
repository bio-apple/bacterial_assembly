"""JSON API routes for host status and job/machine lists."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, session

from web.http.auth import login_required
from web.infra.host_status import host_view
from web.infra.pg import connection
from web.read_models.job_list_read import list_jobs_for_viewer
from web.read_models.machine_task_read import list_machine_active_jobs


def register_routes(bp: Blueprint) -> None:
    @bp.get("/api/host", endpoint="host_status")
    @login_required
    def host_status():
        return jsonify(host=host_view(current_app.config["DATA_ROOT"]))

    @bp.get("/api/jobs", endpoint="list_jobs")
    @login_required
    def list_jobs():
        return jsonify(
            jobs=list_jobs_for_viewer(connection, session["username"], limit=100)
        )

    @bp.get("/api/machine/active-jobs", endpoint="machine_active_jobs")
    @login_required
    def machine_active_jobs():
        return jsonify(jobs=list_machine_active_jobs(connection))
