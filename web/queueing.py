"""工作项投递: mark deliverable in PostgreSQL, then deliver via the RQ adapter.

Callers import ``enqueue_step`` from here only. Redis/RQ primitives live in
``web.rq_adapter`` (ADR-0002). Delivery compensation lives in
``web.task_scheduler.ensure_active_deliveries`` and is invoked from
``release_run_slot`` / ``job_recovery`` — not from every Worker claim.
"""

from __future__ import annotations

from web import rq_adapter
from web.pg import connection
from web.rq_adapter import ASSEMBLY_QUEUE, QC_QUEUE
from web.step_store import mark_deliverable
from web import task_lifecycle


def enqueue_step(step_id: str, worker_type: str, *, job_timeout: int = 86400):
    """投递工作项: ensure PostgreSQL queued, then deliver on Redis/RQ."""
    from web import rq_jobs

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
