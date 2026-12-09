"""任务列表读模型：viewer scope、筛选、分页与列表 DTO。"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, ContextManager

from flask import abort

from web.job_serialize import (
    JOB_STATUSES,
    data_file,
    elapsed_seconds,
    format_duration,
    serialize_job,
)
from web.ownership import can_rerun_job, jobs_owner_clause
from web.pg import execute
from web.platform_admin import is_platform_admin
from web.users_store import list_user_accounts


def parse_filter_date(value: str | None):
    if value is None or value == "":
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        abort(400, description="日期范围不正确。")
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        abort(400, description="日期范围不正确。")


def history_filters(
    args: Mapping[str, str],
    *,
    known_modules: set[str],
    allow_owner_filter: bool,
    connection: Callable[[], ContextManager],
) -> dict:
    sample = args.get("sample", "") or ""
    if "\x00" in sample:
        abort(400, description="样本编号不正确。")
    module_id = args.get("module", "") or ""
    if module_id and module_id not in known_modules:
        abort(400, description="没有这个分析模块。")
    status = args.get("status", "") or ""
    if status and status not in JOB_STATUSES:
        abort(400, description="没有这个任务状态。")
    owner_filter = (args.get("owner", "") or "").strip() if allow_owner_filter else ""
    if "\x00" in owner_filter:
        abort(400, description="所属用户不正确。")
    if owner_filter:
        known_owners = {account["username"] for account in list_user_accounts()}
        with connection() as db:
            for row in execute(db, "SELECT DISTINCT owner FROM jobs").fetchall():
                known_owners.add(row["owner"])
        if owner_filter not in known_owners:
            abort(400, description="没有这个所属用户。")
    start = parse_filter_date(args.get("start", ""))
    end = parse_filter_date(args.get("end", ""))
    if start and end and start > end:
        abort(400, description="日期范围不正确。")
    return {
        "sample": sample,
        "module": module_id,
        "status": status,
        "owner": owner_filter,
        "start": start.isoformat() if start else "",
        "end": end.isoformat() if end else "",
        "start_date": start,
        "end_date": end,
    }


def history_where(viewer: str, filters: Mapping[str, Any]) -> tuple[str, list]:
    scope_sql, params = jobs_owner_clause(viewer, owner_filter=filters.get("owner") or "")
    clauses: list[str] = []
    params = list(params)
    if scope_sql != "TRUE":
        clauses.append(scope_sql)
    if filters.get("sample"):
        clauses.append("strpos(sample, %s) > 0")
        params.append(filters["sample"])
    if filters.get("module"):
        clauses.append("module_id = %s")
        params.append(filters["module"])
    if filters.get("status"):
        clauses.append("status = %s")
        params.append(filters["status"])
    if filters.get("start_date"):
        clauses.append("created_at >= %s")
        params.append(filters["start"])
    if filters.get("end_date"):
        clauses.append("created_at < %s")
        params.append((filters["end_date"] + timedelta(days=1)).isoformat())
    where = " AND ".join(clauses) if clauses else "TRUE"
    return where, params


def present_history_job(
    row: Mapping,
    modules: Mapping[str, Mapping],
    current_time: datetime,
    viewer: str,
) -> dict:
    from web.job_artifacts import inputs_ready

    job = serialize_job(row)
    module = modules.get(job["module_id"], {})
    job["module_name"] = module.get("name", job["module_id"])
    job["module_code"] = module.get("code", "—")
    job["log_available"] = data_file(row["log_path"]) is not None
    job["result_available"] = data_file(row["archive_path"]) is not None
    job["inputs_available"] = inputs_ready(row)
    job["can_rerun"] = can_rerun_job(row, viewer)
    job["runtime_seconds"] = elapsed_seconds(
        job["started_at"], job["completed_at"], current_time
    )
    job["runtime_label"] = (
        "等待开始" if job["runtime_seconds"] is None else format_duration(job["runtime_seconds"])
    )
    return job


def fetch_history_page(
    connection: Callable[[], ContextManager],
    *,
    viewer: str,
    filters: Mapping[str, Any],
    page: int,
    page_size: int,
    modules: Mapping[str, Mapping],
) -> dict:
    where, params = history_where(viewer, filters)
    with connection() as db:
        total_count = execute(
            db,
            "SELECT COUNT(*) AS total FROM jobs WHERE {}".format(where),
            tuple(params),
        ).fetchone()["total"]
        total_pages = max(1, (total_count + page_size - 1) // page_size)
        page = min(page, total_pages)
        rows = execute(
            db,
            "SELECT * FROM jobs WHERE {} ORDER BY created_at DESC, id DESC "
            "LIMIT %s OFFSET %s".format(where),
            tuple(params + [page_size, (page - 1) * page_size]),
        ).fetchall()
    current_time = datetime.now(timezone.utc)
    jobs = [present_history_job(row, modules, current_time, viewer) for row in rows]
    filtered = any(
        filters[key] for key in ("sample", "module", "status", "owner", "start", "end")
    )
    view_filters = {
        key: filters[key] for key in ("sample", "module", "status", "owner", "start", "end")
    }
    admin_view = is_platform_admin(viewer)
    owner_choices: list[str] = []
    if admin_view:
        known = {account["username"] for account in list_user_accounts()}
        with connection() as db:
            for row in execute(
                db, "SELECT DISTINCT owner FROM jobs ORDER BY owner"
            ).fetchall():
                known.add(row["owner"])
        owner_choices = sorted(known)
    return {
        "jobs": jobs,
        "page": page,
        "total_pages": total_pages,
        "total_count": total_count,
        "filters": view_filters,
        "filtered": filtered,
        "show_owner_filter": admin_view,
        "owner_choices": owner_choices,
    }


def list_jobs_for_viewer(
    connection: Callable[[], ContextManager],
    viewer: str,
    *,
    limit: int = 100,
) -> list[dict]:
    """Dashboard/API job list: same visibility scope as 任务列表, no filters."""
    scope_sql, params = jobs_owner_clause(viewer)
    where = scope_sql if scope_sql != "TRUE" else "TRUE"
    query_params: list = list(params)
    with connection() as db:
        rows = execute(
            db,
            "SELECT id, module_id, status, assemblers, threads, sample, archive_path, "
            "created_at, updated_at, started_at, completed_at, error, owner "
            "FROM jobs WHERE {} ORDER BY created_at DESC, id DESC LIMIT %s".format(where),
            tuple(query_params + [limit]),
        ).fetchall()
    return [serialize_job(row) for row in rows]


def present_overview_job(row: Mapping, modules: Mapping[str, Mapping]) -> dict:
    job = serialize_job(row)
    module = modules.get(job["module_id"], {})
    job["module_name"] = module.get("name", job["module_id"])
    job["module_code"] = module.get("code", "—")
    return job


def overview_for_owner(
    connection: Callable[[], ContextManager],
    owner: str,
    modules: Mapping[str, Mapping],
) -> dict:
    """Owner overview cards: counts, recent jobs, and available report archives."""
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
    reports = []
    for row in report_rows:
        job = present_overview_job(row, modules)
        if job["archive_available"]:
            reports.append(job)
    return {
        "counts": counts,
        "active_count": counts["queued"] + counts["running"] + counts["cancelling"],
        "total_count": sum(counts.values()),
        "recent_jobs": [present_overview_job(row, modules) for row in recent_rows],
        "reports": reports,
    }
