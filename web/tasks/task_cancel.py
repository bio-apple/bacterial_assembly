"""任务取消 module: cancelling is authoritative; adapters stop containers / invalidate RQ.

PostgreSQL cancelling + verified container stop before slot release.
``cancel_requested`` column is retained but reads go through ``job_is_cancelling``
so the flag is not a second truth leaked across claim/lease/workers.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass

from web.infra.pg import connection
from web.tasks.task_lifecycle import utc_now
from web.infra import rq_adapter
from web.tasks import task_lifecycle
from web.tasks import task_scheduler

logger = logging.getLogger(__name__)

CANCELLABLE_STATUSES = ("queued", "running", "cancelling")
STOP_FAILED_PREFIX = "取消未完成："


def job_row_is_cancelling(job: Mapping) -> bool:
    """Single read helper for a locked/fetched job row (status + optional flag)."""
    status = job.get("status")
    if status in {"cancelling", "cancelled"}:
        return True
    return bool(job.get("cancel_requested"))


def job_is_cancelling(job_id: str) -> bool:
    """Read helper used by claim/lease/rq_jobs instead of dual status+flag checks."""
    try:
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT status, cancel_requested FROM jobs WHERE id = %s",
                    (job_id,),
                )
                job = cur.fetchone()
    except Exception:
        return False
    if job is None:
        return False
    return job_row_is_cancelling(job)


def _cursor_rows(cur) -> list:
    """Rows from fetchall, or repeated fetchone (minimal test cursors)."""
    fetchall = getattr(cur, "fetchall", None)
    if callable(fetchall):
        return list(fetchall())
    rows = []
    while True:
        row = cur.fetchone()
        if row is None:
            break
        rows.append(row)
    return rows


@dataclass(frozen=True)
class CancelOutcome:
    """Result of a cancel request, read back from PostgreSQL."""

    status: str | None  # job status after the call; None if the job does not exist
    previous_status: str | None
    accepted: bool  # False when the job is missing or not in a cancellable state
    stopped: bool  # tool containers verified stopped (or not applicable)
    error: str | None = None
    owner: str | None = None
    sample: str | None = None
    notice_kind: str | None = None  # e.g. "cancelled" when the route should note_job


def stop_job_containers(job_id: str) -> tuple[bool, str | None]:
    """Adapter: stop tool containers for a job."""
    from web.infra.ops_counters import bump
    from web.infra.ops_log import ops_log

    try:
        from scripts.docker_executor import get_executor, tool_runtime

        tool_runtime()
        stopped, error = get_executor().stop_job(str(job_id))
        if not stopped:
            bump("docker_stop_failures")
            ops_log(
                logger,
                logging.WARNING,
                "could not stop containers for job %s",
                job_id,
                job_id=job_id,
                reason=error,
            )
        return stopped, error
    except Exception as error:  # noqa: BLE001
        bump("docker_stop_failures")
        logger.exception(
            "could not stop containers for job %s job_id=%s reason=%s",
            job_id,
            job_id,
            type(error).__name__,
        )
        return False, "无法停止分析容器（{}）".format(type(error).__name__)


# Compatibility alias for tests / older call sites.
_stop_containers = stop_job_containers


def request_cancel(job_id: str, *, owner: str | None = None) -> CancelOutcome:
    """
    queued/running/cancelling -> cancelling -> stop containers -> cancelled.

    Pending/queued steps are cancelled immediately (they never started); running
    steps are only marked cancelled after the containers are verified stopped.
    Pass ``owner`` to restrict the request to that owner's job.
    When status becomes ``cancelled``, ``notice_kind`` is ``cancelled`` so the
    HTTP route can write the lab notice without re-deriving cancel semantics.
    """
    with connection() as conn:
        with conn.cursor() as cur:
            task_scheduler.acquire_scheduler_lock(cur)
            cur.execute(
                "SELECT status, owner, sample FROM jobs WHERE id = %s FOR UPDATE",
                (job_id,),
            )
            row = cur.fetchone()
            if row is None or (owner is not None and row["owner"] != owner):
                return CancelOutcome(None, None, False, False, "job not found")
            previous = row["status"]
            job_owner = row["owner"]
            sample = row["sample"]
            if previous not in CANCELLABLE_STATUSES:
                return CancelOutcome(
                    previous, previous, False, True, None, job_owner, sample, None
                )
            now = utc_now()
            actor = "user:{}".format(owner) if owner else "system:cancel"
            if previous != "cancelling":
                task_lifecycle.transition_job(
                    cur,
                    job_id,
                    to_status="cancelling",
                    actor=actor,
                    reason="cancel requested",
                    require_from={"queued", "running"},
                )
            else:
                task_lifecycle.record_transition(
                    cur,
                    subject_type="job",
                    subject_id=job_id,
                    job_id=job_id,
                    from_status="cancelling",
                    to_status="cancelling",
                    actor=actor,
                    reason="cancel retry",
                )
            # Keep column for now; centralized reads via job_is_cancelling.
            cur.execute(
                """
                UPDATE jobs
                SET cancel_requested = TRUE,
                    cancel_requested_at = COALESCE(cancel_requested_at, %s),
                    updated_at = %s
                WHERE id = %s
                """,
                (now, now, job_id),
            )
            cur.execute(
                """
                SELECT id, status FROM job_steps
                WHERE job_id = %s AND status IN ('pending', 'queued')
                FOR UPDATE
                """,
                (job_id,),
            )
            open_steps = _cursor_rows(cur)
            for step in open_steps:
                task_lifecycle.transition_step(
                    cur,
                    str(step["id"]),
                    to_status="cancelled",
                    actor=actor,
                    reason="job cancelled",
                    error="job cancelled",
                )
            cur.execute(
                "SELECT id FROM job_steps WHERE job_id = %s",
                (job_id,),
            )
            all_step_ids = [str(row["id"]) for row in _cursor_rows(cur)]
    logger.info("cancel requested job=%s previous_status=%s", job_id, previous)

    for step_id in all_step_ids:
        try:
            rq_adapter.invalidate_step_deliveries(step_id)
        except Exception:
            logger.exception("Could not invalidate RQ deliveries for step %s", step_id)

    # Stop tool containers while the job is still ``cancelling`` (not yet terminal).
    # Use ``_stop_containers`` alias so tests can patch the adapter seam.
    stopped, stop_error = _stop_containers(job_id)

    now = utc_now()
    with connection() as conn:
        with conn.cursor() as cur:
            if not stopped:
                message = STOP_FAILED_PREFIX + (stop_error or "无法停止分析容器")
                cur.execute(
                    """
                    UPDATE jobs SET error = %s, updated_at = %s
                    WHERE id = %s AND status = 'cancelling'
                    """,
                    (message, now, job_id),
                )
                logger.error("cancel incomplete job=%s: %s", job_id, message)
                return CancelOutcome(
                    "cancelling", previous, True, False, message, job_owner, sample, None
                )
            cur.execute(
                """
                SELECT id, status FROM job_steps
                WHERE job_id = %s AND status IN ('pending', 'queued', 'running')
                FOR UPDATE
                """,
                (job_id,),
            )
            for step in _cursor_rows(cur):
                task_lifecycle.transition_step(
                    cur,
                    str(step["id"]),
                    to_status="cancelled",
                    actor="system:cancel",
                    reason="containers stopped",
                    error="job cancelled",
                )
            task_lifecycle.transition_job(
                cur,
                job_id,
                to_status="cancelled",
                actor="system:cancel",
                reason="containers stopped",
                clear_error=True,
                require_from={"cancelling"},
                set_completed=True,
            )
            cur.execute(
                """
                UPDATE jobs
                SET error = CASE WHEN error LIKE %s THEN NULL ELSE error END
                WHERE id = %s AND status = 'cancelled'
                """,
                (STOP_FAILED_PREFIX + "%", job_id),
            )
            cur.execute("SELECT status FROM jobs WHERE id = %s", (job_id,))
            final = cur.fetchone()
    final_status = final["status"] if final else None
    notice = "cancelled" if final_status == "cancelled" else None
    if final_status == "cancelled":
        # release slot only after containers verified stopped.
        task_scheduler.release_run_slot()
    logger.info("cancel finished job=%s status=%s", job_id, final_status)
    return CancelOutcome(
        final_status, previous, True, True, None, job_owner, sample, notice
    )


def cancel_rq_job(job_id: str) -> CancelOutcome:
    return request_cancel(job_id)
