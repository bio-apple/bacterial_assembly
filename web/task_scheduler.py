"""全局任务排队: admission, terminal slot release; 工作项投递补偿 is separate."""

from __future__ import annotations

import logging

from web.pg import connection
from web.queueing import enqueue_step
from web.step_store import mark_deliverable_on_cursor, new_id, utc_now

logger = logging.getLogger(__name__)


def acquire_scheduler_lock(cur) -> None:
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended('analysis-task-fifo', 0))")


def insert_job_steps(cur, job_id: str, assemblers: list[str]) -> list[str]:
    """Insert pending steps for a catalog row using the caller's transaction."""
    step_ids: list[str] = []
    validatefastq_id = new_id()
    cur.execute(
        """
        INSERT INTO job_steps (
            id, job_id, step_name, step_type, software, status, worker_type
        ) VALUES (%s, %s, 'validatefastq', 'validatefastq', 'ValidateFastq', 'pending', 'qc')
        """,
        (validatefastq_id, job_id),
    )
    step_ids.append(validatefastq_id)
    fastp_id = new_id()
    cur.execute(
        """
        INSERT INTO job_steps (
            id, job_id, step_name, step_type, software, status, worker_type
        ) VALUES (%s, %s, 'fastp', 'fastp', 'fastp', 'pending', 'qc')
        """,
        (fastp_id, job_id),
    )
    step_ids.append(fastp_id)
    for method in assemblers:
        sid = new_id()
        cur.execute(
            """
            INSERT INTO job_steps (
                id, job_id, step_name, step_type, software, status, worker_type
            ) VALUES (%s, %s, %s, 'assembly', %s, 'pending', 'assembly')
            """,
            (sid, job_id, method, method),
        )
        step_ids.append(sid)
        qid = new_id()
        cur.execute(
            """
            INSERT INTO job_steps (
                id, job_id, step_name, step_type, software, status, worker_type
            ) VALUES (%s, %s, %s, 'quast', %s, 'pending', 'qc')
            """,
            (qid, job_id, "quast:{}".format(method), method),
        )
        step_ids.append(qid)
    summary_id = new_id()
    cur.execute(
        """
        INSERT INTO job_steps (
            id, job_id, step_name, step_type, software, status, worker_type
        ) VALUES (%s, %s, 'summary', 'summary', 'summary', 'pending', 'qc')
        """,
        (summary_id, job_id),
    )
    step_ids.append(summary_id)
    return step_ids


def attach_job_plan(cur, job_id: str, assemblers: list[str]) -> list[str]:
    """Attach the step plan after the jobs row is written under the queue-order lock."""
    return insert_job_steps(cur, job_id, assemblers)


def finish_job(
    job_id: str,
    *,
    status: str,
    error: str | None = None,
    skip_open_steps: bool = False,
) -> None:
    """Write a terminal analysis-task status, then release the run slot."""
    now = utc_now()
    with connection() as conn:
        with conn.cursor() as cur:
            if error is None:
                cur.execute(
                    """
                    UPDATE jobs
                    SET status = %s, completed_at = %s, updated_at = %s, error = NULL
                    WHERE id = %s AND status NOT IN ('cancelling', 'cancelled')
                    """,
                    (status, now, now, job_id),
                )
            else:
                cur.execute(
                    """
                    UPDATE jobs
                    SET status = %s, error = %s, completed_at = %s, updated_at = %s
                    WHERE id = %s AND status NOT IN ('cancelling', 'cancelled')
                    """,
                    (status, error, now, now, job_id),
                )
            if skip_open_steps:
                cur.execute(
                    """
                    UPDATE job_steps
                    SET status = 'skipped', error = %s, completed_at = %s, updated_at = %s
                    WHERE job_id = %s AND status IN ('pending', 'queued')
                    """,
                    (error or status, now, now, job_id),
                )
    release_run_slot()


def compensate_failed_enqueue(
    job_id: str, error: str = "Could not start analysis queue"
) -> None:
    """Mark the PostgreSQL job failed when enqueue fails after the catalog insert."""
    try:
        finish_job(job_id, status="failed", error=error, skip_open_steps=True)
    except Exception:
        logger.exception("Could not compensate Postgres job %s", job_id)


def start_job(job_id: str) -> None:
    release_run_slot(raise_for_job_id=job_id)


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
    now = utc_now()
    if first_step["status"] == "pending":
        mark_deliverable_on_cursor(cur, str(first_step["id"]))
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
                            UPDATE jobs
                            SET status = 'queued', started_at = NULL, updated_at = %s
                            WHERE id = %s AND status = 'running'
                              AND NOT EXISTS (
                                SELECT 1 FROM job_steps
                                WHERE job_id = %s AND status = 'running'
                              )
                            """,
                            (utc_now(), admitted_job_id, admitted_job_id),
                        )
            if admitted_job_id is not None and admitted_job_id == raise_for_job_id:
                raise
            logger.exception("Could not enqueue queued analysis step %s", step["id"])
            return


def ensure_active_deliveries() -> None:
    """工作项投递补偿: redeliver queued steps for running analysis tasks."""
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


def start_next_queued_job(*, raise_for_job_id: str | None = None) -> str | None:
    """Alias for ``release_run_slot`` (admit + delivery compensate)."""
    return release_run_slot(raise_for_job_id=raise_for_job_id)
