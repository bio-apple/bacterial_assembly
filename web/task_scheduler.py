"""全局任务排队: admission, terminal slot release; 工作项投递补偿 is separate."""

from __future__ import annotations

import logging

from web.pg import connection
from web.queueing import enqueue_step
from web.step_store import mark_deliverable_on_cursor, utc_now
from web import task_lifecycle

logger = logging.getLogger(__name__)


def acquire_scheduler_lock(cur) -> None:
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended('analysis-task-fifo', 0))")


def finish_job(
    job_id: str,
    *,
    status: str,
    error: str | None = None,
    skip_open_steps: bool = False,
    actor: str = "system:scheduler",
) -> None:
    """Write a terminal analysis-task status, then release the run slot."""
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT status FROM jobs WHERE id = %s FOR UPDATE",
                (job_id,),
            )
            job = cur.fetchone()
            if job is None:
                release_run_slot()
                return
            if job["status"] in {"cancelling", "cancelled"}:
                release_run_slot()
                return
            if skip_open_steps:
                cur.execute(
                    """
                    SELECT id, status FROM job_steps
                    WHERE job_id = %s AND status IN ('pending', 'queued')
                    FOR UPDATE
                    """,
                    (job_id,),
                )
                for row in cur.fetchall():
                    task_lifecycle.transition_step(
                        cur,
                        str(row["id"]),
                        to_status="skipped",
                        actor=actor,
                        reason=error or status,
                        error=error or status,
                    )
            task_lifecycle.transition_job(
                cur,
                job_id,
                to_status=status,
                actor=actor,
                reason=error or status,
                error=error,
                clear_error=error is None,
                set_completed=True,
            )
    release_run_slot()


def compensate_failed_enqueue(
    job_id: str, error: str = "Could not start analysis queue"
) -> None:
    """Keep the job recoverable in PostgreSQL when Redis delivery fails (ADR-0005).

    No longer marks the analysis task failed as the primary path. Relies on
    queued status + ensure_active_deliveries / outbox pump.
    """
    try:
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT status FROM jobs WHERE id = %s FOR UPDATE",
                    (job_id,),
                )
                job = cur.fetchone()
                if job is None:
                    return
                if job["status"] == "running":
                    task_lifecycle.transition_job(
                        cur,
                        job_id,
                        to_status="queued",
                        actor="system:enqueue-compensate",
                        reason=error,
                        clear_started=True,
                    )
                elif job["status"] == "queued":
                    cur.execute(
                        "UPDATE jobs SET error = %s, updated_at = %s WHERE id = %s",
                        (error, utc_now(), job_id),
                    )
                cur.execute(
                    """
                    SELECT id, worker_type, status FROM job_steps
                    WHERE job_id = %s AND step_name IN ('validatefastq', 'noop')
                    ORDER BY CASE step_name WHEN 'validatefastq' THEN 0 ELSE 1 END
                    LIMIT 1
                    """,
                    (job_id,),
                )
                first = cur.fetchone()
                if first is not None and first["status"] in {"pending", "queued", "failed"}:
                    if first["status"] == "pending":
                        mark_deliverable_on_cursor(cur, str(first["id"]))
                    else:
                        task_lifecycle.enqueue_outbox(
                            cur,
                            step_id=str(first["id"]),
                            job_id=job_id,
                            worker_type=str(first["worker_type"] or "qc"),
                        )
        logger.warning(
            "Enqueue failed for job %s; left recoverable in PostgreSQL (%s)",
            job_id,
            error,
        )
    except Exception:
        logger.exception("Could not compensate Postgres job %s", job_id)


def start_job(job_id: str) -> str | None:
    """Admit next queued task (raising Redis failures for ``job_id``). Returns admitted id."""
    return release_run_slot(raise_for_job_id=job_id)


def _queued_steps_awaiting_delivery(cur, job_id: str) -> list[dict]:
    cur.execute(
        """
        SELECT id, worker_type FROM job_steps
        WHERE job_id = %s AND status = 'queued'
        """,
        (job_id,),
    )
    return list(cur.fetchall())


def _admit_oldest_queued(cur) -> tuple[str | None, list[dict]]:
    cur.execute(
        """
        SELECT id FROM jobs
        WHERE status = 'queued'
        ORDER BY created_at, id
        LIMIT 1
        FOR UPDATE
        """
    )
    queued = cur.fetchone()
    if queued is None:
        return None, []
    cur.execute(
        """
        SELECT id, worker_type, status FROM job_steps
        WHERE job_id = %s AND step_name IN ('validatefastq', 'noop')
        ORDER BY CASE step_name WHEN 'validatefastq' THEN 0 ELSE 1 END
        LIMIT 1
        """,
        (queued["id"],),
    )
    first_step = cur.fetchone()
    if first_step is None or first_step["status"] not in {"pending", "queued"}:
        return None, []
    if first_step["status"] == "pending":
        mark_deliverable_on_cursor(cur, str(first_step["id"]))
    task_lifecycle.transition_job(
        cur,
        str(queued["id"]),
        to_status="running",
        actor="system:scheduler",
        reason="admit",
        set_started=True,
        require_from={"queued"},
    )
    return str(queued["id"]), [first_step]


def _enqueue_steps(
    steps: list[dict],
    *,
    raise_for_job_id: str | None = None,
    admitted_job_id: str | None = None,
) -> None:
    for step in steps:
        try:
            enqueue_step(str(step["id"]), str(step["worker_type"]))
        except Exception:
            if admitted_job_id is not None:
                with connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            SELECT status FROM jobs WHERE id = %s FOR UPDATE
                            """,
                            (admitted_job_id,),
                        )
                        job = cur.fetchone()
                        if job and job["status"] == "running":
                            cur.execute(
                                """
                                SELECT 1 FROM job_steps
                                WHERE job_id = %s AND status = 'running'
                                LIMIT 1
                                """,
                                (admitted_job_id,),
                            )
                            if cur.fetchone() is None:
                                task_lifecycle.transition_job(
                                    cur,
                                    admitted_job_id,
                                    to_status="queued",
                                    actor="system:enqueue-compensate",
                                    reason="redis delivery failed after admit",
                                    clear_started=True,
                                )
                        task_lifecycle.enqueue_outbox(
                            cur,
                            step_id=str(step["id"]),
                            job_id=admitted_job_id,
                            worker_type=str(step["worker_type"]),
                        )
            if admitted_job_id is not None and admitted_job_id == raise_for_job_id:
                raise
            logger.exception("Could not enqueue queued analysis step %s", step["id"])
            return


def pump_delivery_outbox() -> int:
    """Pump undelivered 待投递记录 into Redis (best-effort)."""
    with connection() as conn:
        with conn.cursor() as cur:
            acquire_scheduler_lock(cur)
            cur.execute("SELECT id FROM jobs WHERE status = 'cancelling' LIMIT 1")
            if cur.fetchone() is not None:
                return 0
            rows = task_lifecycle.list_undelivered_outbox(cur)
    delivered = 0
    for row in rows:
        step_id = row.get("step_id")
        if not step_id:
            continue
        if row.get("job_status") in {"cancelling", "cancelled"}:
            continue
        if row.get("step_status") not in {"queued", "pending", "failed"}:
            with connection() as conn:
                with conn.cursor() as cur:
                    task_lifecycle.mark_outbox_delivered(cur, str(step_id))
            continue
        try:
            enqueue_step(str(step_id), str(row.get("worker_type") or "qc"))
            delivered += 1
        except Exception:
            logger.exception("Outbox pump failed for step %s", step_id)
    return delivered


def ensure_active_deliveries() -> None:
    """工作项投递补偿: redeliver queued steps for running analysis tasks."""
    try:
        task_lifecycle.reclaim_expired_leases()
    except Exception:
        logger.exception("Lease reclaim failed during delivery compensation")
    pump_delivery_outbox()
    steps_to_enqueue: list[dict] = []
    with connection() as conn:
        with conn.cursor() as cur:
            acquire_scheduler_lock(cur)
            cur.execute("SELECT id FROM jobs WHERE status = 'cancelling' LIMIT 1")
            if cur.fetchone() is not None:
                return
            cur.execute("SELECT id FROM jobs WHERE status = 'running' ORDER BY created_at, id")
            for active in cur.fetchall():
                steps_to_enqueue.extend(
                    _queued_steps_awaiting_delivery(cur, str(active["id"]))
                )
    _enqueue_steps(steps_to_enqueue)


def admit_next_queued_job(*, raise_for_job_id: str | None = None) -> str | None:
    """全局任务排队准入: admit the oldest queued task when no task is running."""
    next_job_id = None
    steps_to_enqueue: list[dict] = []
    with connection() as conn:
        with conn.cursor() as cur:
            acquire_scheduler_lock(cur)
            cur.execute("SELECT id FROM jobs WHERE status = 'cancelling' LIMIT 1")
            if cur.fetchone() is not None:
                return None
            cur.execute("SELECT id FROM jobs WHERE status = 'running' LIMIT 1")
            if cur.fetchone() is not None:
                return None
            next_job_id, steps_to_enqueue = _admit_oldest_queued(cur)
    _enqueue_steps(
        steps_to_enqueue,
        raise_for_job_id=raise_for_job_id,
        admitted_job_id=next_job_id,
    )
    return next_job_id


def release_run_slot(*, raise_for_job_id: str | None = None) -> str | None:
    """Compensate active deliveries, then admit the next queued analysis task."""
    ensure_active_deliveries()
    return admit_next_queued_job(raise_for_job_id=raise_for_job_id)
