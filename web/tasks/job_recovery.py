"""断点续跑: orchestrate recovery after application-service interruption."""

from __future__ import annotations

import logging

from web.accounts.notices import note_job
from web.infra.pg import connect, connection
from web.tasks.step_store import resume_reset_interrupted_step
from web.tasks.task_scheduler import acquire_scheduler_lock, admit_next_queued_job
from web.tasks.work_item_delivery import ensure_active_deliveries
from web.tasks.work_item_layout import clear_work_item_outputs

logger = logging.getLogger(__name__)

_RECOVERY_LOCK_KEY = "analysis-breakpoint-resume"


def _try_begin_recovery_leadership():
    """Hold a session advisory lock so only one process runs断点续跑."""
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS ok",
                (_RECOVERY_LOCK_KEY,),
            )
            row = cur.fetchone()
            ok = bool(row["ok"] if isinstance(row, dict) else row[0])
        if not ok:
            conn.close()
            return None
        return conn
    except Exception:
        conn.close()
        raise


def _end_recovery_leadership(conn) -> None:
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_advisory_unlock(hashtextextended(%s, 0))",
                (_RECOVERY_LOCK_KEY,),
            )
    finally:
        conn.close()


def _stop_job_containers(job_id: str) -> None:
    """Best-effort stop; unlike cancel,断点续跑 continues even if stop fails."""
    try:
        from web.tasks.task_cancel import stop_job_containers

        stopped, error = stop_job_containers(job_id)
        if not stopped:
            logger.warning(
                "Could not stop containers for job %s during breakpoint resume: %s",
                job_id,
                error,
            )
    except Exception:
        logger.exception("Container stop failed during breakpoint resume for job %s", job_id)


def _finish_cancelling_jobs() -> list[str]:
    from web.tasks.task_cancel import request_cancel

    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM jobs WHERE status = 'cancelling' ORDER BY created_at, id")
            rows = cur.fetchall()
    finished: list[str] = []
    for row in rows:
        job_id = str(row["id"])
        try:
            outcome = request_cancel(job_id)
            if outcome.status == "cancelled":
                finished.append(job_id)
            else:
                logger.warning(
                    "Cancelling job %s still %s after recovery cancel",
                    job_id,
                    outcome.status,
                )
        except Exception:
            logger.exception("Could not finish cancelling job %s during recovery", job_id)
    return finished


def _list_interrupted_running_steps(cur) -> list[dict]:
    cur.execute(
        """
        SELECT s.*
        FROM job_steps s
        JOIN jobs j ON j.id = s.job_id
        WHERE s.status = 'running'
          AND j.status = 'running'
        ORDER BY s.updated_at, s.id
        FOR UPDATE OF s
        """
    )
    return list(cur.fetchall())


def _load_job(cur, job_id: str) -> dict | None:
    cur.execute("SELECT * FROM jobs WHERE id = %s", (job_id,))
    return cur.fetchone()


def _note_resumed(job: dict) -> None:
    with connection() as conn:
        note_job(conn, str(job["owner"]), str(job.get("sample") or ""), str(job["id"]), "resumed")


def _advance_queue_after_recovery() -> None:
    ensure_active_deliveries()
    admit_next_queued_job()


def recover_interrupted_analysis() -> dict:
    """
    Startup断点续跑: finish cancelling jobs, redo interrupted running work items,
    then advance the global FIFO queue.

    Only one process runs the strategy (advisory lock). Others skip and only
    ensure deliveries / admit so queued work can still catch up.
    """
    empty = {
        "cancelled": [],
        "redelivered_steps": [],
        "resumed_jobs": [],
        "skipped": False,
    }
    leader = _try_begin_recovery_leadership()
    if leader is None:
        _advance_queue_after_recovery()
        empty["skipped"] = True
        return empty

    summary = dict(empty)
    try:
        summary["cancelled"] = _finish_cancelling_jobs()

        with connection() as conn:
            with conn.cursor() as cur:
                acquire_scheduler_lock(cur)
                interrupted = _list_interrupted_running_steps(cur)
                jobs_by_id: dict[str, dict] = {}
                for step in interrupted:
                    job_id = str(step["job_id"])
                    if job_id not in jobs_by_id:
                        job = _load_job(cur, job_id)
                        if job is not None:
                            jobs_by_id[job_id] = job

        for job_id in jobs_by_id:
            _stop_job_containers(job_id)

        reset_steps: list[dict] = []
        with connection() as conn:
            with conn.cursor() as cur:
                acquire_scheduler_lock(cur)
                for step in interrupted:
                    job = jobs_by_id.get(str(step["job_id"]))
                    if job is None:
                        continue
                    clear_work_item_outputs(job, step)
                    reset = resume_reset_interrupted_step(cur, str(step["id"]))
                    if reset is not None:
                        reset_steps.append(reset)

        # PG reset only; Redis redelivery goes through ensure_active_deliveries.
        resumed_jobs: set[str] = set()
        for step in reset_steps:
            summary["redelivered_steps"].append(str(step["id"]))
            resumed_jobs.add(str(step["job_id"]))

        for job_id in resumed_jobs:
            job = jobs_by_id.get(job_id)
            if job is None:
                continue
            try:
                _note_resumed(job)
                summary["resumed_jobs"].append(job_id)
            except Exception:
                logger.exception("Could not record resume notice for job %s", job_id)

        _advance_queue_after_recovery()
        from web.infra.ops_counters import bump
        from web.infra.ops_log import ops_log

        bump("recovery_runs")
        ops_log(
            logger,
            logging.INFO,
            "breakpoint resume finished cancelled=%s resumed_jobs=%s steps=%s",
            len(summary["cancelled"]),
            len(summary["resumed_jobs"]),
            len(summary["redelivered_steps"]),
            reason="breakpoint resume",
        )
        return summary
    finally:
        _end_recovery_leadership(leader)
