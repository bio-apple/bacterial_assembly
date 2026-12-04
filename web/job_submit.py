"""Shared adapter: enqueue an analysis job on the Postgres/RQ pipeline."""

from __future__ import annotations

import logging

from web.cancel import CANCELLABLE_STATUSES
from web.task_backend import use_rq_pipeline
from web.task_scheduler import start_job

logger = logging.getLogger(__name__)


def enqueue_rq_pipeline(*, job_id: str) -> bool:
    """
    Start the first QC work item when TASK_BACKEND=postgres_rq.
    Returns True if the RQ path was used.
    """
    if not use_rq_pipeline():
        return False
    start_job(job_id)
    return True


def compensate_failed_enqueue(job_id: str, error: str = "Could not start analysis queue") -> None:
    """Mark the PostgreSQL job failed when enqueue fails after the catalog insert."""
    try:
        from web.pg import connection
        from web.step_store import utc_now

        now = utc_now()
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE jobs
                    SET status = 'failed', error = %s, completed_at = %s, updated_at = %s
                    WHERE id = %s AND status = ANY(%s)
                    """,
                    (error, now, now, job_id, list(CANCELLABLE_STATUSES)),
                )
                cur.execute(
                    """
                    UPDATE job_steps
                    SET status = 'skipped', error = %s, completed_at = %s, updated_at = %s
                    WHERE job_id = %s AND status IN ('pending', 'queued')
                    """,
                    (error, now, now, job_id),
                )
        from web.task_scheduler import start_next_queued_job

        start_next_queued_job()
    except Exception:
        logger.exception("Could not compensate Postgres job %s", job_id)


def submit_analysis_task(
    *,
    job_id: str,
    owner: str,
    sample: str,
    assemblers: list[str],
    threads: int,
    spades_kmers: str | None,
    spades_careful: bool,
    input_r1: str,
    input_r2: str,
    output_dir: str,
    log_path: str,
) -> bool:
    """Compatibility name for the intake enqueue. Compensation lives there."""
    from web.analysis_task_intake import enqueue_analysis_task

    enqueue_analysis_task(job_id=job_id)
    return use_rq_pipeline()
