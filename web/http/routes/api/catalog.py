"""JSON API routes."""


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

from web.http.auth import csrf_token, login_required
from web.infra.host_status import deploy_directories, host_view
from web.read_models.job_list_read import (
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
from web.http.api_contract import JOB_STATUS_LABELS, JOB_STATUSES
from web.read_models.job_serialize import (
    ASSEMBLERS,
    parse_positive_int,
    serialize_job,
)
from web.read_models.machine_task_read import list_machine_active_jobs
from web.intake.modules import group_enabled_modules
from web.read_models.overview_read import (
    bar_chart,
    daily_submissions,
    pipeline_stations,
    status_distribution,
)
from web.infra.pg import connection, execute
from web.accounts.viewer import current_viewer


SORT_CHOICES = (
    ("created", "提交时间"),
    ("started", "起始时间"),
    ("completed", "结束时间"),
    ("runtime", "运行时间"),
)


def register_routes(bp: Blueprint) -> None:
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

