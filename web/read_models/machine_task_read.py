"""跨账号活动任务的最小化机器级只读视图。"""

from __future__ import annotations

from collections.abc import Callable
from typing import ContextManager

from web.infra.pg import execute, json_safe
from web.read_models.step_read_model import aggregate_step_progress

ACTIVE_JOB_STATUSES = ("queued", "running", "cancelling")


def list_machine_active_jobs(
    connection: Callable[[], ContextManager],
) -> list[dict]:
    """Return only the approved runtime metadata for every active shared-queue job."""
    with connection() as db:
        rows = execute(
            db,
            """
            SELECT id, owner, status, assemblers, created_at, updated_at,
                   started_at, completed_at
            FROM jobs
            WHERE status = ANY(%s)
            ORDER BY created_at ASC, id ASC
            """,
            (list(ACTIVE_JOB_STATUSES),),
        ).fetchall()

    active_jobs = []
    for row in rows:
        active_jobs.append(
            {
                "label": "分析任务",
                "username": row["owner"],
                "status": row["status"],
                "queued_at": json_safe(row["created_at"]),
                "started_at": json_safe(row["started_at"]),
                "progress": aggregate_step_progress(row),
            }
        )
    return active_jobs
