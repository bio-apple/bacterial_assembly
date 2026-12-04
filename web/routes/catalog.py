"""Catalog, history, and module overview HTTP handlers."""

from __future__ import annotations

from collections.abc import Mapping

from flask import (
    Blueprint,
    abort,
    current_app,
    get_flashed_messages,
    jsonify,
    render_template,
    request,
    session,
)

from web.host_status import deploy_directories, host_view
from web.job_list_read import fetch_history_page, history_filters, list_jobs_for_viewer
from web.job_serialize import (
    ASSEMBLERS,
    JOB_STATUSES,
    JOB_STATUS_LABELS,
    parse_positive_int,
    serialize_job,
)
from web.machine_task_read import list_machine_active_jobs
from web.modules import group_enabled_modules
from web.pg import execute
from web.platform_admin import is_platform_admin


def register_routes(bp: Blueprint, hooks) -> None:
    login_required = hooks.login_required
    csrf_token = hooks.csrf_token
    connection = hooks.connection

    def overview_jobs(owner: str) -> dict:
        modules = {module["id"]: module for module in current_app.config["ANALYSIS_MODULES"]}
        with connection() as db:
            count_rows = execute(
                db,
                "SELECT status, COUNT(*) AS total FROM jobs WHERE owner = %s GROUP BY status",
                (owner,),
            ).fetchall()
            recent_rows = execute(
                db,
                "SELECT * FROM jobs WHERE owner = %s ORDER BY created_at DESC, id DESC LIMIT 6",
                (owner,),
            ).fetchall()
            report_rows = execute(
                db,
                "SELECT * FROM jobs WHERE owner = %s AND archive_path IS NOT NULL "
                "ORDER BY created_at DESC, id DESC LIMIT 5",
                (owner,),
            ).fetchall()
        counts = {status: 0 for status in JOB_STATUSES}
        for row in count_rows:
            if row["status"] in counts:
                counts[row["status"]] = row["total"]

        def present(row: Mapping) -> dict:
            job = serialize_job(row)
            module = modules.get(job["module_id"], {})
            job["module_name"] = module.get("name", job["module_id"])
            job["module_code"] = module.get("code", "—")
            return job

        reports = []
        for row in report_rows:
            job = present(row)
            if job["archive_available"]:
                reports.append(job)
        return {
            "counts": counts,
            "active_count": counts["queued"] + counts["running"] + counts["cancelling"],
            "total_count": sum(counts.values()),
            "recent_jobs": [present(row) for row in recent_rows],
            "reports": reports,
        }

    def module_usage(owner: str) -> dict:
        with connection() as db:
            rows = execute(
                db,
                "SELECT module_id, "
                "COUNT(*) FILTER (WHERE status = 'queued') AS queued, "
                "COUNT(*) FILTER (WHERE status = 'running') AS running, "
                "COUNT(*) FILTER (WHERE status = 'cancelling') AS cancelling, "
                "MAX(created_at) AS last_used_at "
                "FROM jobs WHERE owner = %s GROUP BY module_id",
                (owner,),
            ).fetchall()
        return {
            row["module_id"]: {
                "queued": row["queued"],
                "running": row["running"],
                "cancelling": row["cancelling"],
                "last_used_at": row["last_used_at"],
            }
            for row in rows
        }

    def owned_sample_names(owner: str) -> list[str]:
        with connection() as db:
            rows = execute(
                db,
                "SELECT name FROM samples WHERE owner = %s ORDER BY name",
                (owner,),
            ).fetchall()
        return [row["name"] for row in rows]

    @bp.get("/overview", endpoint="overview")
    @login_required
    def overview():
        return render_template(
            "overview.html",
            username=session["username"],
            csrf_token=csrf_token(),
            modules=current_app.config["ANALYSIS_MODULES"],
            machine_jobs=list_machine_active_jobs(connection),
            **overview_jobs(session["username"]),
        )

    @bp.get("/device", endpoint="device_info")
    @login_required
    def device_info():
        return render_template(
            "device.html",
            username=session["username"],
            csrf_token=csrf_token(),
            host=host_view(current_app.config["DATA_ROOT"]),
            deploy_dirs=deploy_directories(current_app.config),
        )

    @bp.get("/api/host", endpoint="host_status")
    @login_required
    def host_status():
        return jsonify(host=host_view(current_app.config["DATA_ROOT"]))

    @bp.get("/modules", endpoint="module_index")
    @login_required
    def module_index():
        modules = current_app.config["ANALYSIS_MODULES"]
        return render_template(
            "modules.html",
            username=session["username"],
            csrf_token=csrf_token(),
            modules=modules,
            categories=group_enabled_modules(modules, module_usage(session["username"])),
        )

    @bp.get("/", endpoint="dashboard")
    @login_required
    def dashboard():
        return render_template(
            "dashboard.html",
            username=session["username"],
            csrf_token=csrf_token(),
            assemblers=ASSEMBLERS,
            samples=owned_sample_names(session["username"]),
        )

    @bp.get("/history", endpoint="job_history")
    @login_required
    def job_history():
        page = parse_positive_int(request.args.get("page", "1"))
        if page is None:
            abort(400, description="page must be a positive integer")
        viewer = session["username"]
        admin_view = is_platform_admin(viewer)
        known_modules = {module["id"] for module in current_app.config["ANALYSIS_MODULES"]}
        filters = history_filters(
            request.args,
            known_modules=known_modules,
            allow_owner_filter=admin_view,
            connection=connection,
        )
        modules = {module["id"]: module for module in current_app.config["ANALYSIS_MODULES"]}
        page_data = fetch_history_page(
            connection,
            viewer=viewer,
            filters=filters,
            page=page,
            page_size=50,
            modules=modules,
        )
        return render_template(
            "history.html",
            username=viewer,
            csrf_token=csrf_token(),
            jobs=page_data["jobs"],
            page=page_data["page"],
            total_pages=page_data["total_pages"],
            total_count=page_data["total_count"],
            filters=page_data["filters"],
            filtered=page_data["filtered"],
            status_choices=JOB_STATUSES,
            status_labels=JOB_STATUS_LABELS,
            show_owner_filter=page_data["show_owner_filter"],
            owner_choices=page_data["owner_choices"],
            messages=get_flashed_messages(),
        )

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
