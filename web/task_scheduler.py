"""Global FIFO admission and recovery for complete analysis tasks."""

from __future__ import annotations

import logging

from web.pg import connection
from web.queueing import enqueue_step
from web.step_store import utc_now

logger = logging.getLogger(__name__)


def acquire_scheduler_lock(cur) -> None:
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended('analysis-task-fifo', 0))")


def may_claim_queued_step(cur, step: dict, job: dict) -> bool:
    """Return whether a queued task's first step owns the global FIFO slot."""
    if job["status"] != "queued" or step["step_name"] not in {"validatefastq", "noop"}:
        return False
    cur.execute("SELECT id FROM jobs WHERE status IN ('running', 'cancelling') LIMIT 1")
    if cur.fetchone() is not None:
        return False
    cur.execute(
        """
        SELECT id FROM jobs
        WHERE status = 'queued'
        ORDER BY created_at, id
        LIMIT 1
        """
    )
    first_queued = cur.fetchone()
    return first_queued is not None and str(first_queued["id"]) == str(step["job_id"])


def start_job(job_id: str) -> None:
    start_next_queued_job(raise_for_job_id=job_id)


def start_next_queued_job(*, raise_for_job_id: str | None = None) -> str | None:
    """Activate the oldest queued task, or resume queued steps for active tasks."""
    next_job_id = None
    steps_to_enqueue: list[dict] = []
    with connection() as conn:
        with conn.cursor() as cur:
            acquire_scheduler_lock(cur)
            cur.execute("SELECT id FROM jobs WHERE status = 'cancelling' LIMIT 1")
            if cur.fetchone() is not None:
                return None
            cur.execute("SELECT id FROM jobs WHERE status = 'running' ORDER BY created_at, id")
            active_jobs = cur.fetchall()
            if active_jobs:
                for active in active_jobs:
                    cur.execute(
                        """
                        SELECT id, worker_type FROM job_steps
                        WHERE job_id = %s AND status = 'queued'
                        """,
                        (active["id"],),
                    )
                    steps_to_enqueue.extend(cur.fetchall())
            else:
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
                    return None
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
                    return None
                now = utc_now()
                cur.execute(
                    """
                    UPDATE job_steps SET status = 'queued', updated_at = %s
                    WHERE id = %s AND status = 'pending'
                    """,
                    (now, first_step["id"]),
                )
                cur.execute(
                    """
                    UPDATE jobs
                    SET status = 'running',
                        started_at = COALESCE(started_at, %s),
                        updated_at = %s
                    WHERE id = %s AND status = 'queued'
                    """,
                    (now, now, queued["id"]),
                )
                next_job_id = str(queued["id"])
                steps_to_enqueue.append(first_step)

    for step in steps_to_enqueue:
        try:
            enqueue_step(str(step["id"]), str(step["worker_type"]))
        except Exception:
            if next_job_id is not None:
                with connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            UPDATE jobs
                            SET status = 'queued', started_at = NULL, updated_at = %s
                            WHERE id = %s AND status = 'running'
                              AND NOT EXISTS (
                                SELECT 1 FROM job_steps
                                WHERE job_id = %s AND status = 'running'
                              )
                            """,
                            (utc_now(), next_job_id, next_job_id),
                        )
            if next_job_id is not None and next_job_id == raise_for_job_id:
                raise
            logger.exception("Could not enqueue queued analysis step %s", step["id"])
            return None
    return next_job_id
