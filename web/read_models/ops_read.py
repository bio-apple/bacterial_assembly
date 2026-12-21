"""只读运维快照：队列/状态计数、cancelling 列表、最近恢复通知、进程计数。"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from typing import Any, ContextManager

from web.infra.ops_counters import process_role, snapshot as counter_snapshot
from web.infra.pg import execute, json_safe
from web.read_models.job_serialize import JOB_STATUS_LABELS

DEFAULT_RESUMED_LIMIT = 20


def job_status_counts(
    connection: Callable[[], ContextManager],
) -> dict[str, int]:
    with connection() as db:
        rows = execute(
            db,
            """
            SELECT status, COUNT(*) AS n
            FROM jobs
            GROUP BY status
            """,
        ).fetchall()
    counts = {status: 0 for status in JOB_STATUS_LABELS}
    for row in rows:
        status = str(row["status"])
        counts[status] = int(row["n"] or 0)
    return counts


def list_cancelling_jobs(
    connection: Callable[[], ContextManager],
) -> list[dict[str, Any]]:
    with connection() as db:
        rows = execute(
            db,
            """
            SELECT id, owner, sample, status, error, created_at, updated_at, started_at
            FROM jobs
            WHERE status = 'cancelling'
            ORDER BY updated_at DESC NULLS LAST, created_at DESC, id DESC
            """,
        ).fetchall()
    return [_job_row(row) for row in rows]


def list_recent_resumed(
    connection: Callable[[], ContextManager],
    *,
    limit: int = DEFAULT_RESUMED_LIMIT,
) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 100))
    with connection() as db:
        rows = execute(
            db,
            """
            SELECT n.id AS notice_id, n.job_id, n.message, n.created_at,
                   n.owner AS username, j.sample, j.status AS job_status, j.owner
            FROM notices n
            LEFT JOIN jobs j ON j.id = n.job_id
            WHERE n.kind = 'resumed'
            ORDER BY n.id DESC
            LIMIT %s
            """,
            (limit,),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        job_status = row.get("job_status")
        out.append(
            {
                "notice_id": row["notice_id"],
                "job_id": str(row["job_id"]) if row.get("job_id") is not None else None,
                "message": row["message"],
                "created_at": json_safe(row["created_at"]),
                "username": row.get("username") or row.get("owner"),
                "sample": row.get("sample"),
                "job_status": job_status,
                "job_status_label": (
                    JOB_STATUS_LABELS.get(str(job_status)) if job_status else None
                ),
            }
        )
    return out


def build_ops_metrics(
    connection: Callable[[], ContextManager],
) -> dict[str, Any]:
    with connection() as db:
        queue_row = execute(
            db,
            """
            SELECT
              COUNT(*) FILTER (WHERE status = 'queued') AS queued,
              COUNT(*) FILTER (WHERE status = 'running') AS running,
              COUNT(*) FILTER (WHERE status = 'cancelling') AS cancelling
            FROM jobs
            WHERE status IN ('queued', 'running', 'cancelling')
            """,
        ).fetchone()
    status_counts = job_status_counts(connection)
    return {
        "process": {
            "role": process_role(),
            "pid": os.getpid(),
        },
        "queue": {
            "queued": int(queue_row["queued"] or 0),
            "running": int(queue_row["running"] or 0),
            "cancelling": int(queue_row["cancelling"] or 0),
        },
        "job_status_counts": status_counts,
        "counters": counter_snapshot(),
        "cancelling_jobs": list_cancelling_jobs(connection),
        "recent_resumed": list_recent_resumed(connection),
    }


def overview_ops_panels(
    connection: Callable[[], ContextManager],
) -> dict[str, Any]:
    return {
        "cancelling_jobs": list_cancelling_jobs(connection),
        "recent_resumed": list_recent_resumed(connection, limit=10),
    }


def _job_row(row: Mapping) -> dict[str, Any]:
    status = str(row["status"])
    return {
        "id": str(row["id"]),
        "owner": row["owner"],
        "sample": row.get("sample"),
        "status": status,
        "status_label": JOB_STATUS_LABELS.get(status, status),
        "error": row.get("error"),
        "created_at": json_safe(row.get("created_at")),
        "updated_at": json_safe(row.get("updated_at")),
        "started_at": json_safe(row.get("started_at")),
    }
