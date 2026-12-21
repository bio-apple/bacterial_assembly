"""任务列表读模型：viewer scope、筛选、分页与列表 DTO。"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, ContextManager

from web.http.api_contract import JOB_STATUS_LABELS, JOB_STATUSES
from web.read_models.job_serialize import (
    ASSEMBLERS,
    data_file,
    elapsed_seconds,
    format_duration,
    serialize_job,
)
from web.accounts.viewer import viewer_for
from web.infra.pg import execute, json_safe
from web.accounts.users_store import list_user_accounts
from web.read_models.step_read_model import batch_step_progress


class HistoryQueryError(ValueError):
    """Invalid 任务列表 filter or sort; HTTP adapters map this to 400."""


def parse_filter_date(value: str | None):
    if value is None or value == "":
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise HistoryQueryError("日期范围不正确。")
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise HistoryQueryError("日期范围不正确。")


SORT_COLUMNS = ("created", "started", "completed", "runtime")
SORT_DIRECTIONS = ("asc", "desc")
PAGE_SIZES = (10, 20, 50)
DEFAULT_SORT = "created"
DEFAULT_DIRECTION = "desc"
DEFAULT_PAGE_SIZE = 50
EXPORT_ROW_LIMIT = 10000

_SORT_SQL = {
    "created": "created_at",
    "started": "started_at",
    "completed": "completed_at",
    # 运行时间: 结束时间（未结束则当前时间）减起始时间；没有起始时间则为空。
    "runtime": "EXTRACT(EPOCH FROM (COALESCE(completed_at, now()) - started_at))",
}


def _multi_values(args: Mapping[str, str], key: str) -> list[str]:
    getlist = getattr(args, "getlist", None)
    if getlist is not None:
        return [value for value in getlist(key) if value != ""]
    value = args.get(key, "")
    return [value] if value else []


def history_options(args: Mapping[str, str]) -> dict:
    """排序与每页条数；非法值与筛选一致地返回 400，不静默回退默认值。"""
    sort = args.get("sort", "") or DEFAULT_SORT
    if sort not in SORT_COLUMNS:
        raise HistoryQueryError("没有这个排序列。")
    direction = args.get("dir", "") or DEFAULT_DIRECTION
    if direction not in SORT_DIRECTIONS:
        raise HistoryQueryError("排序方向不正确。")
    raw_size = args.get("size", "") or str(DEFAULT_PAGE_SIZE)
    try:
        size = int(raw_size)
    except ValueError:
        size = 0
    if size not in PAGE_SIZES:
        raise HistoryQueryError("每页条数不正确。")
    return {"sort": sort, "dir": direction, "size": size}


def history_order_by(sort: str, direction: str) -> str:
    """ORDER BY 子句：空值永远排最后，同值按任务 ID 兜底以保证翻页稳定。"""
    return "{} {} NULLS LAST, id DESC".format(_SORT_SQL[sort], direction.upper())


def history_query(filters: Mapping[str, Any], options: Mapping[str, Any]) -> dict:
    """URL 查询参数：只含非空筛选与非默认的排序、每页条数。"""
    query: dict[str, Any] = {}
    for key in ("q", "module", "status", "owner", "start", "end"):
        if filters.get(key):
            query[key] = filters[key]
    if filters.get("assemblers"):
        query["assembler"] = list(filters["assemblers"])
    if options["sort"] != DEFAULT_SORT:
        query["sort"] = options["sort"]
    if options["dir"] != DEFAULT_DIRECTION:
        query["dir"] = options["dir"]
    if options["size"] != DEFAULT_PAGE_SIZE:
        query["size"] = options["size"]
    return query


def history_filters(
    args: Mapping[str, str],
    *,
    known_modules: set[str],
    allow_owner_filter: bool,
    connection: Callable[[], ContextManager],
) -> dict:
    search = (args.get("q", "") or "").strip()
    if "\x00" in search:
        raise HistoryQueryError("搜索内容不正确。")
    assemblers = _multi_values(args, "assembler")
    for name in assemblers:
        if name not in ASSEMBLERS:
            raise HistoryQueryError("没有这个组装方法。")
    assemblers = [name for name in ASSEMBLERS if name in assemblers]
    module_id = args.get("module", "") or ""
    if module_id and module_id not in known_modules:
        raise HistoryQueryError("没有这个分析模块。")
    status = args.get("status", "") or ""
    if status and status not in JOB_STATUSES:
        raise HistoryQueryError("没有这个任务状态。")
    owner_filter = (args.get("owner", "") or "").strip() if allow_owner_filter else ""
    if "\x00" in owner_filter:
        raise HistoryQueryError("所属用户不正确。")
    if owner_filter:
        known_owners = {account["username"] for account in list_user_accounts()}
        with connection() as db:
            for row in execute(db, "SELECT DISTINCT owner FROM jobs").fetchall():
                known_owners.add(row["owner"])
        if owner_filter not in known_owners:
            raise HistoryQueryError("没有这个所属用户。")
    start = parse_filter_date(args.get("start", ""))
    end = parse_filter_date(args.get("end", ""))
    if start and end and start > end:
        raise HistoryQueryError("日期范围不正确。")
    return {
        "q": search,
        "assemblers": assemblers,
        "module": module_id,
        "status": status,
        "owner": owner_filter,
        "start": start.isoformat() if start else "",
        "end": end.isoformat() if end else "",
        "start_date": start,
        "end_date": end,
    }


def history_where(viewer: str, filters: Mapping[str, Any]) -> tuple[str, list]:
    scope_sql, params = viewer_for(viewer).job_scope(filters.get("owner") or "")
    clauses: list[str] = []
    params = list(params)
    if scope_sql != "TRUE":
        clauses.append(scope_sql)
    if filters.get("q"):
        # 样本编号：不区分大小写的子串；任务 ID：前缀（strpos 把 % 和 _ 当字面字符）。
        needle = filters["q"].lower()
        clauses.append("(strpos(lower(sample), %s) > 0 OR strpos(id::text, %s) = 1)")
        params.extend([needle, needle])
    if filters.get("assemblers"):
        # 「包含」且多选取并集；assemblers 列是 JSON 数组文本。
        clauses.append(
            "("
            + " OR ".join("assemblers::jsonb @> %s::jsonb" for _ in filters["assemblers"])
            + ")"
        )
        params.extend(json.dumps([name]) for name in filters["assemblers"])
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
    step_progress: Mapping | None = None,
) -> dict:
    from web.read_models.job_artifacts import inputs_ready

    job = serialize_job(row)
    module = modules.get(job["module_id"], {})
    job["module_name"] = module.get("name", job["module_id"])
    job["module_code"] = module.get("code", "—")
    job["log_available"] = data_file(row["log_path"]) is not None
    job["result_available"] = data_file(row["archive_path"]) is not None
    job["inputs_available"] = inputs_ready(row)
    job["can_rerun"] = viewer_for(viewer).can_rerun(row) and inputs_ready(row)
    job["can_cancel"] = viewer_for(viewer).can_cancel(row)
    job["runtime_seconds"] = elapsed_seconds(
        job["started_at"], job["completed_at"], current_time
    )
    job["runtime_label"] = (
        "等待开始" if job["runtime_seconds"] is None else format_duration(job["runtime_seconds"])
    )
    if step_progress is None:
        job["step_progress"] = None
    else:
        job["step_progress"] = dict(step_progress)
    return job


def fetch_history_page(
    connection: Callable[[], ContextManager],
    *,
    viewer: str,
    filters: Mapping[str, Any],
    page: int,
    page_size: int,
    modules: Mapping[str, Mapping],
    sort: str = DEFAULT_SORT,
    direction: str = DEFAULT_DIRECTION,
) -> dict:
    where, params = history_where(viewer, filters)
    order_by = history_order_by(sort, direction)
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
            "SELECT * FROM jobs WHERE {} ORDER BY {} "
            "LIMIT %s OFFSET %s".format(where, order_by),
            tuple(params + [page_size, (page - 1) * page_size]),
        ).fetchall()
    current_time = datetime.now(timezone.utc)
    progress = batch_step_progress(rows)
    jobs = [
        present_history_job(row, modules, current_time, viewer, progress.get(str(row["id"])))
        for row in rows
    ]
    filter_keys = ("q", "assemblers", "module", "status", "owner", "start", "end")
    filtered = any(filters[key] for key in filter_keys)
    view_filters = {key: filters[key] for key in filter_keys}
    admin_view = viewer_for(viewer).is_admin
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


EXPORT_COLUMNS = (
    "任务ID",
    "样本编号",
    "分析模块",
    "组装方法",
    "所属用户",
    "任务状态",
    "提交时间",
    "起始时间",
    "结束时间",
    "运行时间（秒）",
)


class ExportTooLarge(Exception):
    """符合条件的任务超过导出上限。"""


def _csv_text(value: Any) -> str:
    """Neutralise spreadsheet formulas: cells starting with = + - @ get a leading '."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _iso_utc(value: Any) -> str:
    if not value:
        return ""
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def export_jobs_csv(
    connection: Callable[[], ContextManager],
    *,
    viewer: str,
    filters: Mapping[str, Any],
    sort: str,
    direction: str,
    modules: Mapping[str, Mapping],
    limit: int = EXPORT_ROW_LIMIT,
) -> str:
    """任务导出: metadata of every job the 查看者 sees under ``filters`` as CSV text.

    Raises ``ExportTooLarge`` rather than truncating when more than ``limit`` match.
    """
    where, params = history_where(viewer, filters)
    with connection() as db:
        rows = execute(
            db,
            "SELECT id, sample, module_id, assemblers, owner, status, created_at, "
            "started_at, completed_at FROM jobs WHERE {} ORDER BY {} LIMIT %s".format(
                where, history_order_by(sort, direction)
            ),
            tuple(params + [limit + 1]),
        ).fetchall()
    if len(rows) > limit:
        raise ExportTooLarge(limit)
    now = datetime.now(timezone.utc)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(EXPORT_COLUMNS)
    for row in rows:
        module = modules.get(row["module_id"], {})
        seconds = elapsed_seconds(
            json_safe(row["started_at"]), json_safe(row["completed_at"]), now
        )
        writer.writerow(
            [
                json_safe(row["id"]),
                _csv_text(row["sample"]),
                _csv_text(module.get("name", row["module_id"])),
                _csv_text(";".join(json.loads(row["assemblers"]))),
                _csv_text(row["owner"]),
                JOB_STATUS_LABELS.get(row["status"], row["status"]),
                _iso_utc(row["created_at"]),
                _iso_utc(row["started_at"]),
                _iso_utc(row["completed_at"]),
                "" if seconds is None else seconds,
            ]
        )
    return "\ufeff" + buffer.getvalue()


def list_jobs_for_viewer(
    connection: Callable[[], ContextManager],
    viewer: str,
    *,
    limit: int = 100,
) -> list[dict]:
    """Dashboard/API job list: same visibility scope as 任务列表, no filters."""
    scope_sql, params = viewer_for(viewer).job_scope()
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
