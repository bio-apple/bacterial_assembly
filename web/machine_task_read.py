"""跨账号活动任务的最小化机器级只读视图。"""

from __future__ import annotations

from collections.abc import Callable
from typing import ContextManager

from web.pg import execute, json_safe
from web.step_read_model import job_step_view

ACTIVE_JOB_STATUSES = ("queued", "running", "cancelling")
_FINISHED_STEP_STATUSES = frozenset({"succeeded", "failed"})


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
        work_items = job_step_view(row)["work_items"]
        total_steps = len(work_items)
        finished_steps = sum(
            item["status"] in _FINISHED_STEP_STATUSES for item in work_items
        )
        active_jobs.append(
            {
                "label": "分析任务",
                "username": row["owner"],
                "status": row["status"],
                "queued_at": json_safe(row["created_at"]),
                "started_at": json_safe(row["started_at"]),
                "progress": {
                    "finished_steps": finished_steps,
                    "total_steps": total_steps,
                    "percent": (
                        round(finished_steps * 100 / total_steps)
                        if total_steps
                        else None
                    ),
                },
            }
        )
    return active_jobs
