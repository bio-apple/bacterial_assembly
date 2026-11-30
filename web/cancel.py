"""任务取消 port (PostgreSQL is authoritative; ADR 0014 / 0020 / 0029).

``request_cancel`` moves a job queued/running -> cancelling, stops the tool
containers, and only then marks it cancelled. If the containers cannot be stopped
(TOOL_RUNTIME=docker) the job stays ``cancelling`` with an error message so the
cancellation can be retried; it is never reported as cancelled while tools may
still be running.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from web.pg import connection
from web.step_store import utc_now

logger = logging.getLogger(__name__)

CANCELLABLE_STATUSES = ("queued", "running", "cancelling")
STOP_FAILED_PREFIX = "取消未完成："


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
            cur.execute(
                """
                UPDATE jobs
                SET status = 'cancelling',
                    cancel_requested = TRUE,
                    cancel_requested_at = COALESCE(cancel_requested_at, %s),
                    updated_at = %s
                WHERE id = %s
                """,
                (now, now, job_id),
            )
            cur.execute(
                """
                UPDATE job_steps
                SET status = 'cancelled',
                    completed_at = COALESCE(completed_at, %s),
                    updated_at = %s,
                    error = COALESCE(error, 'job cancelled')
                WHERE job_id = %s AND status IN ('pending', 'queued')
                """,
                (now, now, job_id),
            )
    logger.info("cancel requested job=%s previous_status=%s", job_id, previous)

    # Stop tool containers while the job is still ``cancelling`` (not yet terminal).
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
                UPDATE job_steps
                SET status = 'cancelled',
                    completed_at = COALESCE(completed_at, %s),
                    updated_at = %s,
                    error = COALESCE(error, 'job cancelled')
                WHERE job_id = %s AND status IN ('pending', 'queued', 'running')
                """,
                (now, now, job_id),
            )
            cur.execute(
                """
                UPDATE jobs
                SET status = 'cancelled',
                    completed_at = COALESCE(completed_at, %s),
                    updated_at = %s,
                    error = CASE WHEN error LIKE %s THEN NULL ELSE error END
                WHERE id = %s AND status = 'cancelling'
                """,
                (now, now, STOP_FAILED_PREFIX + "%", job_id),
            )
            cur.execute("SELECT status FROM jobs WHERE id = %s", (job_id,))
            final = cur.fetchone()
    final_status = final["status"] if final else None
    notice = "cancelled" if final_status == "cancelled" else None
    logger.info("cancel finished job=%s status=%s", job_id, final_status)
    return CancelOutcome(
        final_status, previous, True, True, None, job_owner, sample, notice
    )


def _stop_containers(job_id: str) -> tuple[bool, str | None]:
    """
    Stop tool containers for a job.

    Returns ``(True, None)`` when nothing needs stopping (TOOL_RUNTIME=local) or
    all job containers are verified stopped; ``(False, reason)`` otherwise.
    """
    try:
        from scripts.docker_executor import JOB_LABEL, get_executor, tool_runtime

        if tool_runtime() != "docker":
            return True, None
        executor = get_executor()
        executor.stop_job_containers(str(job_id))
        # stop_job_containers swallows per-container errors: verify nothing still runs.
        remaining = executor.client.containers.list(
            filters={"label": "{}={}".format(JOB_LABEL, job_id)}
        )
        if remaining:
            return False, "{} 个分析容器仍在运行".format(len(remaining))
        return True, None
    except Exception as error:  # noqa: BLE001
        logger.exception("could not stop containers for job %s", job_id)
        return False, "无法停止分析容器（{}）".format(type(error).__name__)


# Back-compat name used by older call sites / tests
def cancel_rq_job(job_id: str) -> CancelOutcome:
    return request_cancel(job_id)
