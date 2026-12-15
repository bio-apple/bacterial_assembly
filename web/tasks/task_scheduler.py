"""全局任务排队: admission and terminal slot release.

工作项投递补偿 lives in ``web.tasks.work_item_delivery``; this module calls
``work_item_delivery.ensure_active_deliveries`` (pump + reclaim) then admits.
"""

from __future__ import annotations

import logging

from web.infra.pg import connection
from web.tasks import task_lifecycle
from web.tasks import work_item_delivery
from web.tasks.task_lifecycle import mark_deliverable_on_cursor

logger = logging.getLogger(__name__)

# Compatibility re-exports (callers / tests may still import from here).
compensate_failed_enqueue = work_item_delivery.compensate_failed_enqueue
ensure_active_deliveries = work_item_delivery.ensure_active_deliveries
pump_delivery_outbox = work_item_delivery.pump
enqueue_step = work_item_delivery.deliver_step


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


def start_job(job_id: str) -> str | None:
    """Admit next queued task (raising Redis failures for ``job_id``). Returns admitted id."""
    return release_run_slot(raise_for_job_id=job_id)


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
    if next_job_id is not None:
        from web.infra.ops_log import ops_log

        ops_log(
            logger,
            logging.INFO,
            "admitted queued analysis task",
            job_id=next_job_id,
            admission="admitted",
            reason="admit",
        )
    # Pass module-level enqueue_step so tests can patch task_scheduler.enqueue_step.
    work_item_delivery.deliver_admitted_steps(
        steps_to_enqueue,
        raise_for_job_id=raise_for_job_id,
        admitted_job_id=next_job_id,
        deliver=enqueue_step,
    )
    return next_job_id


def release_run_slot(*, raise_for_job_id: str | None = None) -> str | None:
    """Pump/compensate deliveries, then admit the next queued analysis task."""
    ensure_active_deliveries()
    return admit_next_queued_job(raise_for_job_id=raise_for_job_id)
