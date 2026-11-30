"""Shared adapter: enqueue an analysis job on the Postgres/RQ pipeline."""

from __future__ import annotations

import logging

from web.orchestrator import plan_and_insert_job, start_job
from web.task_backend import use_rq_pipeline

logger = logging.getLogger(__name__)


def enqueue_rq_pipeline(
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
    """
    Plan PG steps and start the first QC work item when TASK_BACKEND=postgres_rq.
    Returns True if the RQ path was used.
    """
    if not use_rq_pipeline():
        return False
    plan_and_insert_job(
        job_id=job_id,
        owner=owner,
        sample=sample,
        assemblers=assemblers,
        threads=threads,
        spades_kmers=spades_kmers,
        spades_careful=spades_careful,
        input_r1=input_r1,
        input_r2=input_r2,
        output_dir=output_dir,
        log_path=log_path,
    )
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
                    WHERE id = %s AND status IN ('queued', 'running', 'cancelling')
                    """,
                    (error, now, now, job_id),
                )
                cur.execute(
                    """
                    UPDATE job_steps
                    SET status = 'skipped', error = %s, completed_at = %s, updated_at = %s
                    WHERE job_id = %s AND status IN ('pending', 'queued')
                    """,
                    (error, now, now, job_id),
                )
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
    """
    After the catalog insert: plan PG steps + enqueue, with unified compensation on failure.
    Returns True if RQ pipeline was used.
    """
    try:
        return enqueue_rq_pipeline(
            job_id=job_id,
            owner=owner,
            sample=sample,
            assemblers=assemblers,
            threads=threads,
            spades_kmers=spades_kmers,
            spades_careful=spades_careful,
            input_r1=input_r1,
            input_r2=input_r2,
            output_dir=output_dir,
            log_path=log_path,
        )
    except Exception:
        logger.exception("submit_analysis_task failed for %s", job_id)
        compensate_failed_enqueue(job_id)
        raise
