"""只读：全局任务排队位次、等待原因、本机拥堵计数、最近恢复通知。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, ContextManager

from web.infra.pg import execute, json_safe
from web.read_models.job_serialize import elapsed_seconds, format_duration

WAIT_REASON_AHEAD = "ahead"
WAIT_REASON_SLOT_HELD = "slot_held"
WAIT_REASON_CANCELLING_GATE = "cancelling_gate"

WAIT_REASON_LABELS = {
    WAIT_REASON_AHEAD: "前方还有其他排队任务，需按提交顺序等待。",
    WAIT_REASON_SLOT_HELD: "已轮到本任务，但本机仍有分析任务占槽。",
    WAIT_REASON_CANCELLING_GATE: "本机有任务正在取消，全局暂停准入。",
}


def machine_queue_counts(
    connection: Callable[[], ContextManager],
) -> dict[str, int]:
    """Count active analysis tasks by status for the shared FIFO queue."""
    with connection() as db:
        row = execute(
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
    return {
        "queued": int(row["queued"] or 0),
        "running": int(row["running"] or 0),
        "cancelling": int(row["cancelling"] or 0),
    }


def queue_wait_for_job(
    connection: Callable[[], ContextManager],
    row: Mapping,
) -> dict[str, Any]:
    """Queue position and wait explanation for one analysis task."""
    job_id = str(row["id"])
    status = row["status"]
    payload: dict[str, Any] = {
        "queue_position": None,
        "ahead_count": None,
        "wait_reason": None,
        "wait_reason_label": None,
        "slot_elapsed_seconds": None,
        "slot_elapsed_label": None,
        "resumed_notice": latest_resumed_notice(connection, job_id),
    }
    if status != "queued":
        return payload

    with connection() as db:
        position_row = execute(
            db,
            """
            SELECT COUNT(*) AS ahead
            FROM jobs
            WHERE status = 'queued'
              AND (created_at, id) < (%s, %s)
            """,
            (row["created_at"], row["id"]),
        ).fetchone()
        ahead = int(position_row["ahead"] or 0)
        cancelling = execute(
            db,
            "SELECT id FROM jobs WHERE status = 'cancelling' LIMIT 1",
        ).fetchone()
        running = execute(
            db,
            """
            SELECT id, started_at, completed_at
            FROM jobs
            WHERE status = 'running'
            ORDER BY started_at NULLS LAST, created_at, id
            LIMIT 1
            """,
        ).fetchone()

    position = ahead + 1
    payload["queue_position"] = position
    payload["ahead_count"] = ahead

    if cancelling is not None:
        reason = WAIT_REASON_CANCELLING_GATE
        label = WAIT_REASON_LABELS[reason]
    elif ahead > 0:
        reason = WAIT_REASON_AHEAD
        label = WAIT_REASON_LABELS[reason]
    elif running is not None:
        reason = WAIT_REASON_SLOT_HELD
        label = WAIT_REASON_LABELS[reason]
        seconds = elapsed_seconds(running["started_at"], running["completed_at"])
        payload["slot_elapsed_seconds"] = seconds
        payload["slot_elapsed_label"] = (
            format_duration(seconds) if seconds is not None else None
        )
    else:
        # 队首且无占槽、无取消门闩：等待下一次准入泵送。
        reason = WAIT_REASON_AHEAD
        label = "已排在队首，等待本机准入。"

    payload["wait_reason"] = reason
    payload["wait_reason_label"] = label
    return payload


def latest_resumed_notice(
    connection: Callable[[], ContextManager],
    job_id: str,
) -> dict[str, Any] | None:
    with connection() as db:
        row = execute(
            db,
            """
            SELECT id, message, created_at
            FROM notices
            WHERE job_id = %s AND kind = 'resumed'
            ORDER BY id DESC
            LIMIT 1
            """,
            (job_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "message": row["message"],
        "created_at": json_safe(row["created_at"]),
    }
