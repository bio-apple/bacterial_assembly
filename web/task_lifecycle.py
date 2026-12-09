"""分析任务 / 工作项状态机、转换记录、租约与待投递记录（ADR-0005）。"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg import errors as pg_errors

from web.pg import connection

logger = logging.getLogger(__name__)

JOB_STATUSES = frozenset(
    {
        "queued",
        "running",
        "cancelling",
        "cancelled",
        "succeeded",
        "partial_success",
        "failed",
    }
)
STEP_STATUSES = frozenset(
    {
        "pending",
        "queued",
        "running",
        "succeeded",
        "failed",
        "cancelled",
        "skipped",
    }
)
JOB_TERMINAL = frozenset({"cancelled", "succeeded", "partial_success", "failed"})
STEP_TERMINAL = frozenset({"succeeded", "failed", "cancelled", "skipped"})

# Legal directed edges (from → to). None means insert/create.
JOB_TRANSITIONS: dict[str | None, frozenset[str]] = {
    None: frozenset({"queued"}),
    "queued": frozenset({"running", "cancelling", "failed"}),
    "running": frozenset({"cancelling", "succeeded", "partial_success", "failed", "queued"}),
    "cancelling": frozenset({"cancelled", "cancelling"}),
}
STEP_TRANSITIONS: dict[str | None, frozenset[str]] = {
    None: frozenset({"pending"}),
    "pending": frozenset({"queued", "cancelled", "skipped"}),
    "queued": frozenset({"running", "cancelled", "skipped", "pending"}),
    "running": frozenset({"succeeded", "failed", "cancelled", "queued"}),
    "failed": frozenset({"queued", "running", "skipped", "cancelled"}),
}

LEASE_TTL_SECONDS = 180
IDEMPOTENCY_TTL = timedelta(hours=24)
ABANDON_BACKSTOP_SECONDS = 7200

_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")


class LifecycleError(ValueError):
    """Illegal status transition or lifecycle invariant violation."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def validate_idempotency_key(raw: str | None) -> str | None:
    if raw is None:
        return None
    key = raw.strip()
    if not key:
        return None
    if not _IDEMPOTENCY_KEY_RE.fullmatch(key):
        raise LifecycleError("invalid idempotency key")
    return key


def assert_job_transition(from_status: str | None, to_status: str) -> None:
    if to_status not in JOB_STATUSES:
        raise LifecycleError("unknown job status {!r}".format(to_status))
    allowed = JOB_TRANSITIONS.get(from_status, frozenset())
    if to_status not in allowed:
        raise LifecycleError(
            "illegal job transition {} -> {}".format(from_status, to_status)
        )


def assert_step_transition(from_status: str | None, to_status: str) -> None:
    if to_status not in STEP_STATUSES:
        raise LifecycleError("unknown step status {!r}".format(to_status))
    if from_status in STEP_TERMINAL and to_status == from_status:
        return
    allowed = STEP_TRANSITIONS.get(from_status, frozenset())
    if to_status not in allowed:
        raise LifecycleError(
            "illegal step transition {} -> {}".format(from_status, to_status)
        )


def assert_job_terminal_integrity(
    *,
    status: str,
    open_step_count: int,
) -> None:
    """结果完整性: terminal success-like statuses require no open steps."""
    if status in {"succeeded", "partial_success"} and open_step_count > 0:
        raise LifecycleError(
            "cannot mark job {} while {} open steps remain".format(
                status, open_step_count
            )
        )


def record_transition(
    cur,
    *,
    subject_type: str,
    subject_id: str,
    job_id: str | None,
    from_status: str | None,
    to_status: str,
    actor: str,
    reason: str | None = None,
) -> None:
    try:
        cur.execute(
            """
            INSERT INTO status_transitions
                (subject_type, subject_id, job_id, from_status, to_status, actor, reason)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                subject_type,
                subject_id,
                job_id,
                from_status,
                to_status,
                actor,
                reason,
            ),
        )
    except pg_errors.UndefinedTable:
        logger.debug("status_transitions table missing; audit row skipped")


def transition_job(
    cur,
    job_id: str,
    *,
    to_status: str,
    actor: str,
    reason: str | None = None,
    error: str | None = None,
    clear_error: bool = False,
    require_from: set[str] | frozenset[str] | None = None,
    set_started: bool = False,
    set_completed: bool = False,
    clear_started: bool = False,
) -> dict[str, Any] | None:
    cur.execute("SELECT * FROM jobs WHERE id = %s FOR UPDATE", (job_id,))
    job = cur.fetchone()
    if job is None:
        return None
    from_status = job["status"]
    if require_from is not None and from_status not in require_from:
        return job
    if from_status == to_status and to_status == "cancelling":
        record_transition(
            cur,
            subject_type="job",
            subject_id=job_id,
            job_id=job_id,
            from_status=from_status,
            to_status=to_status,
            actor=actor,
            reason=reason or "cancel retry",
        )
        return job
    assert_job_transition(from_status, to_status)
    if to_status in {"succeeded", "partial_success"}:
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM job_steps
            WHERE job_id = %s AND status IN ('pending', 'queued', 'running')
            """,
            (job_id,),
        )
        open_count = int(cur.fetchone()["n"])
        assert_job_terminal_integrity(status=to_status, open_step_count=open_count)
    now = utc_now()
    assignments = ["status = %s", "updated_at = %s"]
    params: list[Any] = [to_status, now]
    if set_started:
        assignments.append("started_at = COALESCE(started_at, %s)")
        params.append(now)
    if clear_started:
        assignments.append("started_at = NULL")
    if set_completed or to_status in JOB_TERMINAL:
        assignments.append("completed_at = COALESCE(completed_at, %s)")
        params.append(now)
    if clear_error:
        assignments.append("error = NULL")
    elif error is not None:
        assignments.append("error = %s")
        params.append(error)
    params.append(job_id)
    cur.execute(
        "UPDATE jobs SET {} WHERE id = %s RETURNING *".format(", ".join(assignments)),
        tuple(params),
    )
    updated = cur.fetchone()
    record_transition(
        cur,
        subject_type="job",
        subject_id=job_id,
        job_id=job_id,
        from_status=from_status,
        to_status=to_status,
        actor=actor,
        reason=reason,
    )
    return updated


def transition_step(
    cur,
    step_id: str,
    *,
    to_status: str,
    actor: str,
    reason: str | None = None,
    error: str | None = None,
    exit_code: int | None = None,
    bump_attempt: bool = False,
    refund_attempt: bool = False,
    clear_runtime: bool = False,
    lease_owner: str | None = None,
    lease_ttl_seconds: int = LEASE_TTL_SECONDS,
    container_id: str | None = None,
    image_ref: str | None = None,
    log_path: str | None = None,
) -> dict[str, Any] | None:
    cur.execute("SELECT * FROM job_steps WHERE id = %s FOR UPDATE", (step_id,))
    step = cur.fetchone()
    if step is None:
        return None
    from_status = step["status"]
    assert_step_transition(from_status, to_status)
    now = utc_now()
    assignments = ["status = %s", "updated_at = %s"]
    params: list[Any] = [to_status, now]
    if bump_attempt:
        assignments.append("attempt = attempt + 1")
        assignments.append("started_at = COALESCE(started_at, %s)")
        params.append(now)
    if refund_attempt:
        assignments.append("attempt = GREATEST(attempt - 1, 0)")
    if to_status in STEP_TERMINAL:
        assignments.append("completed_at = COALESCE(completed_at, %s)")
        params.append(now)
        assignments.append("lease_until = NULL")
        assignments.append("lease_owner = NULL")
    if to_status == "queued":
        assignments.append("completed_at = NULL")
        assignments.append("lease_until = NULL")
        assignments.append("lease_owner = NULL")
    if to_status == "running" and lease_owner is not None:
        assignments.append("lease_owner = %s")
        params.append(lease_owner)
        assignments.append("lease_until = %s")
        params.append(now + timedelta(seconds=lease_ttl_seconds))
    if clear_runtime:
        assignments.extend(
            [
                "error = NULL",
                "exit_code = NULL",
                "container_id = NULL",
            ]
        )
    elif error is not None:
        assignments.append("error = %s")
        params.append(error)
    if exit_code is not None:
        assignments.append("exit_code = %s")
        params.append(exit_code)
    if container_id is not None:
        assignments.append("container_id = %s")
        params.append(container_id)
    if image_ref is not None:
        assignments.append("image_ref = %s")
        params.append(image_ref)
    if log_path is not None:
        assignments.append("log_path = %s")
        params.append(log_path)
    params.append(step_id)
    cur.execute(
        "UPDATE job_steps SET {} WHERE id = %s RETURNING *".format(
            ", ".join(assignments)
        ),
        tuple(params),
    )
    updated = cur.fetchone()
    record_transition(
        cur,
        subject_type="step",
        subject_id=step_id,
        job_id=str(step["job_id"]),
        from_status=from_status,
        to_status=to_status,
        actor=actor,
        reason=reason,
    )
    return updated


def mark_deliverable_on_cursor(cur, step_id: str) -> dict[str, Any] | None:
    """Mark pending/failed → queued and write 待投递记录 on the caller's cursor."""
    cur.execute("SELECT * FROM job_steps WHERE id = %s FOR UPDATE", (step_id,))
    step = cur.fetchone()
    if step is None:
        return None
    if step["status"] not in {"pending", "failed"}:
        if step["status"] == "queued":
            return step
        return None
    updated = transition_step(
        cur,
        step_id,
        to_status="queued",
        actor="system:scheduler",
        reason="mark deliverable",
    )
    if updated is not None:
        enqueue_outbox(
            cur,
            step_id=step_id,
            job_id=str(updated["job_id"]),
            worker_type=str(updated.get("worker_type") or "qc"),
        )
    return updated


def touch_job_heartbeat(cur, job_id: str, worker_id: str) -> None:
    """Side-channel job heartbeat while a work item is claimed (same cursor)."""
    now = utc_now()
    cur.execute(
        """
        UPDATE jobs
        SET updated_at = %s,
            heartbeat_at = %s,
            worker_id = %s
        WHERE id = %s AND status = 'running'
        """,
        (now, now, worker_id, job_id),
    )


def renew_step_lease(
    cur,
    step_id: str,
    *,
    worker_id: str,
    ttl_seconds: int = LEASE_TTL_SECONDS,
) -> bool:
    now = utc_now()
    cur.execute(
        """
        UPDATE job_steps
        SET lease_until = %s,
            lease_owner = %s,
            updated_at = %s
        WHERE id = %s
          AND status = 'running'
          AND (lease_owner IS NULL OR lease_owner = %s)
        """,
        (now + timedelta(seconds=ttl_seconds), worker_id, now, step_id, worker_id),
    )
    return cur.rowcount == 1


def enqueue_outbox(cur, *, step_id: str, job_id: str, worker_type: str) -> None:
    try:
        cur.execute(
            """
            INSERT INTO step_delivery_outbox (step_id, job_id, worker_type)
            SELECT %s, %s, %s
            WHERE NOT EXISTS (
                SELECT 1 FROM step_delivery_outbox
                WHERE step_id = %s AND delivered_at IS NULL
            )
            """,
            (step_id, job_id, worker_type, step_id),
        )
    except pg_errors.UndefinedTable:
        return


def mark_outbox_delivered(cur, step_id: str) -> None:
    try:
        cur.execute(
            """
            UPDATE step_delivery_outbox
            SET delivered_at = %s
            WHERE step_id = %s AND delivered_at IS NULL
            """,
            (utc_now(), step_id),
        )
    except pg_errors.UndefinedTable:
        return


def list_undelivered_outbox(cur, *, limit: int = 100) -> list[dict[str, Any]]:
    try:
        cur.execute(
            """
            SELECT o.step_id, o.job_id, o.worker_type, s.status AS step_status, j.status AS job_status
            FROM step_delivery_outbox o
            JOIN job_steps s ON s.id = o.step_id
            JOIN jobs j ON j.id = o.job_id
            WHERE o.delivered_at IS NULL
            ORDER BY o.created_at, o.id
            LIMIT %s
            """,
            (limit,),
        )
        return list(cur.fetchall())
    except pg_errors.UndefinedTable:
        return []


def find_fresh_idempotent_job(
    cur, *, owner: str, idempotency_key: str
) -> dict[str, Any] | None:
    try:
        cur.execute(
            """
            SELECT j.*
            FROM job_idempotency_keys k
            JOIN jobs j ON j.id = k.job_id
            WHERE k.owner = %s
              AND k.idempotency_key = %s
              AND k.created_at >= (NOW() - INTERVAL '24 hours')
            """,
            (owner, idempotency_key),
        )
        return cur.fetchone()
    except pg_errors.UndefinedTable:
        return None


def store_idempotency_key(
    cur, *, owner: str, idempotency_key: str, job_id: str
) -> None:
    try:
        cur.execute(
            """
            INSERT INTO job_idempotency_keys (owner, idempotency_key, job_id)
            VALUES (%s, %s, %s)
            ON CONFLICT (owner, idempotency_key) DO NOTHING
            """,
            (owner, idempotency_key, job_id),
        )
    except pg_errors.UndefinedTable:
        return


def list_expired_leases(cur) -> list[dict[str, Any]]:
    """Running steps past lease; skip cancelling jobs (取消中不进入续跑)."""
    # Status ``running`` plus cancel_requested false is the SQL stand-in for
    # ``not task_cancel.job_row_is_cancelling`` (keep flag reads centralized in Python paths).
    cur.execute(
        """
        SELECT s.*
        FROM job_steps s
        JOIN jobs j ON j.id = s.job_id
        WHERE s.status = 'running'
          AND s.lease_until IS NOT NULL
          AND s.lease_until < NOW()
          AND j.status = 'running'
          AND COALESCE(j.cancel_requested, FALSE) = FALSE
        ORDER BY s.lease_until, s.id
        """
    )
    return list(cur.fetchall())


def reclaim_expired_leases(*, actor: str = "system:lease-reclaim") -> list[str]:
    """租约过期 → 断点续跑语义（整项 queued，退 attempt）。"""
    from web.work_item_layout import clear_work_item_outputs

    reclaimed: list[str] = []
    with connection() as conn:
        with conn.cursor() as cur:
            rows = list_expired_leases(cur)
            for row in rows:
                step_id = str(row["id"])
                job_id = str(row["job_id"])
                updated = transition_step(
                    cur,
                    step_id,
                    to_status="queued",
                    actor=actor,
                    reason="lease expired",
                    refund_attempt=True,
                    clear_runtime=True,
                )
                if updated is None:
                    continue
                enqueue_outbox(
                    cur,
                    step_id=step_id,
                    job_id=job_id,
                    worker_type=str(updated.get("worker_type") or "qc"),
                )
                reclaimed.append(step_id)
    for step_id in reclaimed:
        try:
            clear_work_item_outputs(step_id)
        except Exception:
            logger.exception("Could not clear outputs for reclaimed step %s", step_id)
    return reclaimed


def new_transition_id() -> str:
    return str(uuid.uuid4())
