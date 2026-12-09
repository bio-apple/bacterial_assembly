"""PostgreSQL step state helpers (claim, finish, lease, deliverable)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from web.pg import connection
from web import task_lifecycle

INFRA_ERROR_MARKERS = (
    "docker engine is unavailable",
    "connection refused",
    "temporarily unavailable",
    "broken pipe",
    "network is unreachable",
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


def is_infra_error(message: str) -> bool:
    text = (message or "").lower()
    return any(marker in text for marker in INFRA_ERROR_MARKERS)


def get_step(cur, step_id: str) -> dict[str, Any] | None:
    cur.execute("SELECT * FROM job_steps WHERE id = %s", (step_id,))
    return cur.fetchone()


def get_job(cur, job_id: str) -> dict[str, Any] | None:
    cur.execute("SELECT * FROM jobs WHERE id = %s", (job_id,))
    return cur.fetchone()


def claim_step(step_id: str, worker_id: str) -> dict[str, Any] | None:
    """
    Atomically move step to running if it may start.
    Returns None if the step should not run (already done / cancelled / running elsewhere).
    """
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM job_steps WHERE id = %s FOR UPDATE",
                (step_id,),
            )
            step = cur.fetchone()
            if step is None:
                raise RuntimeError("unknown step_id {}".format(step_id))
            cur.execute(
                "SELECT status, cancel_requested FROM jobs WHERE id = %s FOR UPDATE",
                (step["job_id"],),
            )
            job = cur.fetchone()
            if job is None:
                raise RuntimeError("unknown job_id {}".format(step["job_id"]))
            if job["status"] in {"cancelling", "cancelled"} or job["cancel_requested"]:
                if step["status"] in {"pending", "queued", "running"}:
                    task_lifecycle.transition_step(
                        cur,
                        step_id,
                        to_status="cancelled",
                        actor="system:worker:{}".format(worker_id),
                        reason="job cancelled",
                        error="job cancelled",
                    )
                return None
            if job["status"] != "running":
                return None
            if step["status"] == "succeeded":
                return None
            if step["status"] == "running":
                return None
            if step["status"] in {"cancelled", "skipped"}:
                return None
            if step["status"] == "failed" and step["attempt"] >= step["max_attempts"]:
                return None
            if step["status"] == "failed" and not is_infra_error(step.get("error") or ""):
                return None

            claimed = task_lifecycle.transition_step(
                cur,
                step_id,
                to_status="running",
                actor="system:worker:{}".format(worker_id),
                reason="claim",
                bump_attempt=True,
                clear_runtime=True,
                lease_owner=worker_id,
            )
            now = utc_now()
            cur.execute(
                """
                UPDATE jobs
                SET updated_at = %s,
                    heartbeat_at = %s,
                    worker_id = %s
                WHERE id = %s AND status = 'running'
                """,
                (now, now, worker_id, step["job_id"]),
            )
            return claimed


def finish_step(
    step_id: str,
    *,
    status: str,
    exit_code: int | None = None,
    error: str | None = None,
    container_id: str | None = None,
    image_ref: str | None = None,
    log_path: str | None = None,
) -> dict[str, Any]:
    if status not in {"succeeded", "failed", "cancelled", "skipped"}:
        raise ValueError("invalid terminal step status")
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM job_steps WHERE id = %s FOR UPDATE", (step_id,))
            existing = cur.fetchone()
            if existing is None:
                raise RuntimeError("unknown step_id {}".format(step_id))
            step = task_lifecycle.transition_step(
                cur,
                step_id,
                to_status=status,
                actor="system:worker",
                reason="finish",
                error=error,
                exit_code=exit_code,
            )
            if step is None:
                raise RuntimeError("unknown step_id {}".format(step_id))
            if container_id is not None or image_ref is not None or log_path is not None:
                cur.execute(
                    """
                    UPDATE job_steps
                    SET container_id = COALESCE(%s, container_id),
                        image_ref = COALESCE(%s, image_ref),
                        log_path = COALESCE(%s, log_path),
                        updated_at = %s
                    WHERE id = %s
                    RETURNING *
                    """,
                    (container_id, image_ref, log_path, utc_now(), step_id),
                )
                step = cur.fetchone() or step
            return step


def set_container(step_id: str, container_id: str, image_ref: str | None = None) -> None:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE job_steps
                SET container_id = %s,
                    image_ref = COALESCE(%s, image_ref),
                    updated_at = %s
                WHERE id = %s
                """,
                (container_id, image_ref, utc_now(), step_id),
            )


def job_cancel_requested(job_id: str) -> bool:
    try:
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT status, cancel_requested FROM jobs WHERE id = %s",
                    (job_id,),
                )
                job = cur.fetchone()
    except Exception:
        return False
    if job is None:
        return False
    return bool(job["cancel_requested"]) or job["status"] in {"cancelling", "cancelled"}


def abandon_timeout_running_steps(
    max_age_seconds: int = task_lifecycle.ABANDON_BACKSTOP_SECONDS,
) -> list[str]:
    """最终保底：超长仍 running 的工作项标 failed（耗重试额度）。

    日常僵死由租约回收（断点续跑语义）处理；本路径跳过 cancelling 任务。
    """
    try:
        abandoned: list[str] = []
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT s.id
                    FROM job_steps s
                    JOIN jobs j ON j.id = s.job_id
                    WHERE s.status = 'running'
                      AND j.status = 'running'
                      AND COALESCE(j.cancel_requested, FALSE) = FALSE
                      AND s.updated_at < (NOW() - (%s * INTERVAL '1 second'))
                    ORDER BY s.updated_at, s.id
                    FOR UPDATE OF s
                    """,
                    (max_age_seconds,),
                )
                rows = list(cur.fetchall())
                for row in rows:
                    step_id = str(row["id"])
                    updated = task_lifecycle.transition_step(
                        cur,
                        step_id,
                        to_status="failed",
                        actor="system:abandon-timeout",
                        reason="stale running step reclaimed",
                        error="stale running step reclaimed",
                    )
                    if updated is not None:
                        abandoned.append(step_id)
        return abandoned
    except Exception:
        return []


def heartbeat_job(job_id: str, worker_id: str) -> None:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE jobs
                SET heartbeat_at = %s, worker_id = %s, updated_at = %s
                WHERE id = %s
                """,
                (utc_now(), worker_id, utc_now(), job_id),
            )


def heartbeat_step_lease(step_id: str, worker_id: str) -> bool:
    with connection() as conn:
        with conn.cursor() as cur:
            return task_lifecycle.renew_step_lease(cur, step_id, worker_id=worker_id)


def mark_deliverable_on_cursor(cur, step_id: str) -> dict[str, Any] | None:
    """Mark pending/failed → queued on the caller's cursor. Returns row if updated."""
    cur.execute("SELECT * FROM job_steps WHERE id = %s FOR UPDATE", (step_id,))
    step = cur.fetchone()
    if step is None:
        return None
    if step["status"] not in {"pending", "failed"}:
        if step["status"] == "queued":
            return step
        return None
    updated = task_lifecycle.transition_step(
        cur,
        step_id,
        to_status="queued",
        actor="system:scheduler",
        reason="mark deliverable",
    )
    if updated is not None:
        task_lifecycle.enqueue_outbox(
            cur,
            step_id=step_id,
            job_id=str(updated["job_id"]),
            worker_type=str(updated.get("worker_type") or "qc"),
        )
    return updated


def mark_deliverable(step_id: str) -> dict[str, Any]:
    """Make a work item deliverable in PostgreSQL (pending/failed → queued)."""
    with connection() as conn:
        with conn.cursor() as cur:
            step = mark_deliverable_on_cursor(cur, step_id)
            if step is not None:
                return step
            cur.execute("SELECT * FROM job_steps WHERE id = %s", (step_id,))
            step = cur.fetchone()
            if step is None:
                raise RuntimeError("unknown step_id {}".format(step_id))
            return step


def skip_pending_step(step_id: str, reason: str) -> None:
    """Mark a pending/queued work item skipped (DAG side-path; not a failure)."""
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM job_steps WHERE id = %s FOR UPDATE", (step_id,))
            step = cur.fetchone()
            if step is None or step["status"] not in {"pending", "queued"}:
                return
            task_lifecycle.transition_step(
                cur,
                step_id,
                to_status="skipped",
                actor="system:orchestrator",
                reason=reason,
                error=reason,
            )


def resume_reset_interrupted_step(cur, step_id: str) -> dict[str, Any] | None:
    """断点续跑: running → queued and refund one attempt (not a failure)."""
    cur.execute(
        """
        SELECT s.*, j.status AS job_status, j.cancel_requested
        FROM job_steps s
        JOIN jobs j ON j.id = s.job_id
        WHERE s.id = %s
        FOR UPDATE OF s
        """,
        (step_id,),
    )
    step = cur.fetchone()
    if step is None or step["status"] != "running":
        return None
    if step["job_status"] in {"cancelling", "cancelled"} or step["cancel_requested"]:
        return None
    updated = task_lifecycle.transition_step(
        cur,
        step_id,
        to_status="queued",
        actor="system:breakpoint-resume",
        reason="interrupted running step",
        refund_attempt=True,
        clear_runtime=True,
    )
    if updated is not None:
        task_lifecycle.enqueue_outbox(
            cur,
            step_id=step_id,
            job_id=str(updated["job_id"]),
            worker_type=str(updated.get("worker_type") or "qc"),
        )
    return updated
