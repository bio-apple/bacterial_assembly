"""工作项投递 module: deliver / pump / compensate (RQ via rq_adapter).

Outbox writes stay on ``task_lifecycle.enqueue_outbox``. This module owns Redis
delivery, outbox pump, active-task scan compensation, and enqueue failure recover.
"""

from __future__ import annotations

import logging

from web.infra import rq_adapter
from web.tasks import task_lifecycle
from web.infra.pg import connection
from web.infra.rq_adapter import ASSEMBLY_QUEUE, QC_QUEUE
from web.tasks.step_store import mark_deliverable
from web.tasks.task_lifecycle import mark_deliverable_on_cursor, utc_now

logger = logging.getLogger(__name__)


def deliver_step(step_id: str, worker_type: str, *, job_timeout: int = 86400):
    """投递工作项: ensure PostgreSQL queued, then deliver on Redis/RQ."""
    from web.tasks import rq_jobs

    step = mark_deliverable(step_id)
    step_status = str(step.get("status") or "")
    if step_status in {"running", "succeeded", "cancelled", "skipped"}:
        with connection() as conn:
            with conn.cursor() as cur:
                task_lifecycle.mark_outbox_delivered(cur, step_id)
        return None
    if worker_type == "assembly":
        qname = ASSEMBLY_QUEUE
        func = rq_jobs.run_assembly_step
    elif worker_type == "qc":
        qname = QC_QUEUE
        func = rq_jobs.run_qc_step
    else:
        raise ValueError("worker_type must be assembly or qc")
    rq_job_id = "step-{}-{}".format(step_id, step.get("attempt") or 0)
    from web.infra.ops_log import ops_log

    ops_log(
        logger,
        logging.INFO,
        "deliver work item",
        step_id=step_id,
        job_id=step.get("job_id"),
        delivery="delivered",
    )
    result = rq_adapter.deliver(
        queue_name=qname,
        func=func,
        step_id=step_id,
        rq_job_id=rq_job_id,
        step_status=step_status,
        step_name=step.get("step_name"),
        job_timeout=job_timeout,
    )
    with connection() as conn:
        with conn.cursor() as cur:
            task_lifecycle.mark_outbox_delivered(cur, step_id)
    return result


def _queued_steps_awaiting_delivery(cur, job_id: str) -> list[dict]:
    cur.execute(
        """
        SELECT id, worker_type FROM job_steps
        WHERE job_id = %s AND status = 'queued'
        """,
        (job_id,),
    )
    return list(cur.fetchall())


def _deliver_steps(
    steps: list[dict],
    *,
    raise_for_job_id: str | None = None,
    admitted_job_id: str | None = None,
    deliver=None,
) -> None:
    deliver_fn = deliver or deliver_step
    for step in steps:
        try:
            deliver_fn(str(step["id"]), str(step["worker_type"]))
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


def pump() -> int:
    """Pump undelivered 待投递记录 into Redis (best-effort)."""
    from web.tasks.task_scheduler import acquire_scheduler_lock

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
            deliver_step(str(step_id), str(row.get("worker_type") or "qc"))
            delivered += 1
        except Exception:
            logger.exception("Outbox pump failed for step %s", step_id)
    return delivered


def ensure_active_deliveries() -> None:
    """工作项投递补偿: reclaim leases, pump outbox, redeliver queued steps."""
    from web.tasks.task_scheduler import acquire_scheduler_lock

    try:
        task_lifecycle.reclaim_expired_leases()
    except Exception:
        logger.exception("Lease reclaim failed during delivery compensation")
    pump()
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
    _deliver_steps(steps_to_enqueue)


def compensate_failed_enqueue(
    job_id: str, error: str = "Could not start analysis queue"
) -> None:
    """Keep the job recoverable in PostgreSQL when Redis delivery fails."""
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
        from web.infra.ops_counters import bump
        from web.infra.ops_log import ops_log

        bump("compensate_enqueue")
        ops_log(
            logger,
            logging.WARNING,
            "Enqueue failed for job %s; left recoverable in PostgreSQL (%s)",
            job_id,
            error,
            job_id=job_id,
            delivery="pending",
            reason=error,
        )
    except Exception:
        logger.exception("Could not compensate Postgres job %s", job_id)


def deliver_admitted_steps(
    steps: list[dict],
    *,
    raise_for_job_id: str | None = None,
    admitted_job_id: str | None = None,
    deliver=None,
) -> None:
    """Used by scheduler after 准入 to deliver the first work item(s)."""
    _deliver_steps(
        steps,
        raise_for_job_id=raise_for_job_id,
        admitted_job_id=admitted_job_id,
        deliver=deliver,
    )
