"""Job row DTO and status labels."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app

from web.pg import json_safe
from web.storage_paths import contained_path

from web.api_contract import (  # noqa: F401 — re-export contract constants
    FINISHED_JOB_STATUSES as FINISHED_STATUSES,
    JOB_STATUSES,
    JOB_STATUS_LABELS,
    job_status_label,
)

ASSEMBLERS = ("spades", "unicycler", "shovill", "megahit")
STEP_STATE_LABELS = {
    "queued": "排队中",
    "running": "进行中",
    "succeeded": "已完成",
    "failed": "失败",
    "cancelled": "已取消",
    "skipped": "未执行",
}


def step_state_label(status: str) -> str:
    return STEP_STATE_LABELS.get(status, status)


def column_value(row: Mapping, name: str):
    return row[name] if name in row.keys() else None


def data_file(raw: str | None) -> Path | None:
    if not raw:
        return None
    try:
        path = contained_path(current_app.config["DATA_ROOT"], raw)
    except (OSError, RuntimeError, ValueError):
        return None
    return path if path.is_file() else None


def host_view(data_root: Path) -> dict:
    """Shim — prefer ``web.host_status.host_view``."""
    from web.host_status import host_view as _host_view

    return _host_view(data_root)


def deploy_directories(config: Mapping) -> list[dict]:
    """Shim — prefer ``web.host_status.deploy_directories``."""
    from web.host_status import deploy_directories as _deploy

    return _deploy(config)


def parse_filter_date(value: str | None):
    """Shim — prefer ``web.job_list_read.parse_filter_date``."""
    from web.job_list_read import parse_filter_date as _parse

    return _parse(value)


def parse_positive_int(value: str) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def serialize_job(row: Mapping) -> dict:
    return {
        "id": json_safe(row["id"]),
        "module_id": row["module_id"],
        "status": row["status"],
        "status_label": job_status_label(row["status"]),
        "assemblers": json.loads(row["assemblers"]),
        "threads": row["threads"],
        "archive_available": data_file(row["archive_path"]) is not None,
        "sample": row["sample"],
        "owner": row["owner"],
        "rerun_of": json_safe(row["rerun_of"]) if "rerun_of" in row.keys() else None,
        "created_at": json_safe(row["created_at"]),
        "updated_at": json_safe(row["updated_at"]),
        "started_at": json_safe(row["started_at"]),
        "completed_at": json_safe(row["completed_at"]),
        "attempt": column_value(row, "attempt") or 0,
        "heartbeat_at": json_safe(column_value(row, "heartbeat_at")),
        "worker_id": column_value(row, "worker_id"),
        "cancel_requested_at": json_safe(column_value(row, "cancel_requested_at")),
        "archived_at": json_safe(column_value(row, "archived_at")),
        "process_group_id": column_value(row, "process_group_id"),
        "process_started_at": json_safe(column_value(row, "process_started_at")),
        "error": row["error"],
    }


def elapsed_seconds(
    started_at: str | datetime | None,
    completed_at: str | datetime | None,
    current_time: datetime | None = None,
) -> int | None:
    if not started_at:
        return None

    def parse_timestamp(value: str | datetime) -> datetime:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

    started = parse_timestamp(started_at)
    ended = parse_timestamp(completed_at) if completed_at else current_time or datetime.now(timezone.utc)
    return max(0, int((ended - started).total_seconds()))


def format_duration(seconds: int) -> str:
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return "{}小时 {}分".format(hours, minutes)
    if minutes:
        return "{}分 {}秒".format(minutes, seconds)
    return "{}秒".format(seconds)