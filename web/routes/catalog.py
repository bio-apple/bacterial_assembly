"""Catalog, history, and module overview HTTP handlers."""

from __future__ import annotations

from datetime import datetime, timezone

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    get_flashed_messages,
    jsonify,
    render_template,
    request,
    session,
    url_for,
)

from web.host_status import deploy_directories, host_view
from web.job_list_read import (
    EXPORT_ROW_LIMIT,
    PAGE_SIZES,
    SORT_COLUMNS,
    ExportTooLarge,
    export_jobs_csv,
    fetch_history_page,
    history_filters,
    history_options,
    history_query,
    list_jobs_for_viewer,
    overview_for_owner,
)
from web.job_serialize import (
    ASSEMBLERS,
    JOB_STATUSES,
    JOB_STATUS_LABELS,
    parse_positive_int,
    serialize_job,
)
from web.machine_task_read import list_machine_active_jobs
from web.modules import group_enabled_modules
from web.overview_read import (
    bar_chart,
    daily_submissions,
    pipeline_stations,
    status_distribution,
)
from web.pg import execute
from web.viewer import current_viewer


SORT_CHOICES = (
    ("created", "提交时间"),
    ("started", "起始时间"),
    ("completed", "结束时间"),
    ("runtime", "运行时间"),
)


def register_routes(bp: Blueprint, hooks) -> None:
    login_required = hooks.login_required
    csrf_token = hooks.csrf_token
    connection = hooks.connection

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
        modules = {
            module["id"]: module for module in current_app.config["ANALYSIS_MODULES"]
        }
        owner = session["username"]
        overview_data = overview_for_owner(connection, owner, modules)
        return render_template(
            "overview.html",
            username=owner,
            csrf_token=csrf_token(),
            modules=current_app.config["ANALYSIS_MODULES"],
            machine_jobs=list_machine_active_jobs(connection),
            host=host_view(current_app.config["DATA_ROOT"]),
            submissions=bar_chart(daily_submissions(connection, owner)),
            distribution=status_distribution(overview_data["counts"]),
            stations=pipeline_stations(connection, owner),
            **overview_data,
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
        admin_view = current_viewer().is_admin
        known_modules = {module["id"] for module in current_app.config["ANALYSIS_MODULES"]}
        filters = history_filters(
            request.args,
            known_modules=known_modules,
            allow_owner_filter=admin_view,
            connection=connection,
        )
        options = history_options(request.args)
        modules = {module["id"]: module for module in current_app.config["ANALYSIS_MODULES"]}
        page_data = fetch_history_page(
            connection,
            viewer=viewer,
            filters=filters,
            page=page,
            page_size=options["size"],
            modules=modules,
            sort=options["sort"],
            direction=options["dir"],
        )
        query = history_query(filters, options)
        sort_headers = {}
        for column in SORT_COLUMNS:
            active = options["sort"] == column
            next_dir = (
                ("asc" if options["dir"] == "desc" else "desc") if active else "desc"
            )
            sort_headers[column] = {
                "active": active,
                "aria": (
                    ("ascending" if options["dir"] == "asc" else "descending")
                    if active
                    else "none"
                ),
                "url": url_for(
                    "job_history",
                    **history_query(filters, {**options, "sort": column, "dir": next_dir}),
                ),
            }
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
            options=options,
            query=query,
            sort_headers=sort_headers,
            sort_choices=SORT_CHOICES,
            page_sizes=PAGE_SIZES,
            assembler_choices=ASSEMBLERS,
            status_choices=JOB_STATUSES,
            status_labels=JOB_STATUS_LABELS,
            show_owner_filter=page_data["show_owner_filter"],
            owner_choices=page_data["owner_choices"],
            export_limit=EXPORT_ROW_LIMIT,
            messages=get_flashed_messages(),
        )

    @bp.get("/history/export.csv", endpoint="job_history_export")
    @login_required
    def job_history_export():
        viewer = session["username"]
        known_modules = {module["id"] for module in current_app.config["ANALYSIS_MODULES"]}
        filters = history_filters(
            request.args,
            known_modules=known_modules,
            allow_owner_filter=current_viewer().is_admin,
            connection=connection,
        )
        options = history_options(request.args)
        modules = {module["id"]: module for module in current_app.config["ANALYSIS_MODULES"]}
        try:
            body = export_jobs_csv(
                connection,
                viewer=viewer,
                filters=filters,
                sort=options["sort"],
                direction=options["dir"],
                modules=modules,
            )
        except ExportTooLarge:
            # A plain Response: the app-wide 413 handler is about uploads.
            return Response(
                "符合条件的任务超过 {} 条，请收窄筛选条件后再导出。".format(EXPORT_ROW_LIMIT),
                status=413,
                mimetype="text/plain",
                headers={"Cache-Control": "no-store"},
            )
        filename = "tasks-{}.csv".format(datetime.now(timezone.utc).strftime("%Y%m%d"))
        return Response(
            body,
            mimetype="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="{}"'.format(filename),
                "Cache-Control": "no-store",
            },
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
