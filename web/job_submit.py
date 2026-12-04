"""Compatibility aliases for analysis-task enqueue (logic lives in task_scheduler / intake)."""

from __future__ import annotations

from web.task_scheduler import compensate_failed_enqueue, start_job


def enqueue_rq_pipeline(*, job_id: str) -> bool:
    """Start the global FIFO scheduler for a prepared analysis task."""
    start_job(job_id)
    return True


def submit_analysis_task(
    *,
    job_id: str,
    owner: str = "",
    sample: str = "",
    assemblers: list[str] | None = None,
    threads: int = 0,
    spades_kmers: str | None = None,
    spades_careful: bool = False,
    input_r1: str = "",
    input_r2: str = "",
    output_dir: str = "",
    log_path: str = "",
) -> bool:
    """Compatibility name: enqueue an already-prepared analysis task."""
    from web.analysis_task_intake import enqueue_analysis_task

    enqueue_analysis_task(job_id=job_id)
    return True
