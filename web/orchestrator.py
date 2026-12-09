"""Advance task steps and finalize jobs for the RQ pipeline."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from scripts.assembly_outcome import finished_status, read_outcome
from web.job_paths import work_dir_for_job
from web.job_publish import archive_results_dir, publish_work_to_output
from web.pg import connection
from web.queueing import enqueue_step
from web.step_store import utc_now
from web import task_scheduler

logger = logging.getLogger(__name__)

__all__ = ["on_step_finished"]


def _steps_by_name(cur, job_id: str) -> dict[str, dict]:
    cur.execute("SELECT * FROM job_steps WHERE job_id = %s", (job_id,))
    return {row["step_name"]: row for row in cur.fetchall()}


def _deliver_successor(step_id: str, worker_type: str) -> None:
    """Mark+deliver a successor; Redis failures must not rewrite the finished step."""
    try:
        enqueue_step(step_id, worker_type)
    except Exception:
        logger.exception(
            "Could not deliver work item %s; left queued for delivery compensation",
            step_id,
        )


def on_step_finished(step_id: str, terminal_status: str) -> None:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM job_steps WHERE id = %s", (step_id,))
            step = cur.fetchone()
            if step is None:
                return
            job_id = str(step["job_id"])
            cur.execute("SELECT * FROM jobs WHERE id = %s FOR UPDATE", (job_id,))
            job = cur.fetchone()
            if job is None:
                return
            if job["status"] in {"cancelling", "cancelled"}:
                return
            steps = _steps_by_name(cur, job_id)

    step_name = step["step_name"]
    step_type = step["step_type"]

    if step_type == "validatefastq":
        if terminal_status != "succeeded":
            _fail_job(job_id, "ValidateFastq failed")
            return
        _deliver_successor(str(steps["fastp"]["id"]), "qc")
        return

    if step_type == "fastp":
        if terminal_status != "succeeded":
            _fail_job(job_id, "fastp failed")
            return
        assemblers = json.loads(job["assemblers"])
        for method in assemblers:
            _deliver_successor(str(steps[method]["id"]), "assembly")
        return

    if step_type == "assembly":
        method = step["software"] or step_name
        quast_name = "quast:{}".format(method)
        if terminal_status == "succeeded":
            _deliver_successor(str(steps[quast_name]["id"]), "qc")
        else:
            _skip_step(str(steps[quast_name]["id"]), "assembly failed")
        _maybe_enqueue_summary(job_id)
        return

    if step_type == "quast":
        _maybe_enqueue_summary(job_id)
        return

    if step_type == "summary":
        _finalize_job(job_id)
        return

    if step_type == "noop":
        task_scheduler.finish_job(job_id, status="succeeded")
        return


def _maybe_enqueue_summary(job_id: str) -> None:
    if not (_assemblies_terminal(job_id) and _quasts_terminal(job_id)):
        return
    with connection() as conn:
        with conn.cursor() as cur:
            steps = _steps_by_name(cur, job_id)
            summary = steps.get("summary")
            if summary and summary["status"] in {"pending"}:
                _deliver_successor(str(summary["id"]), "qc")


def _assemblies_terminal(job_id: str) -> bool:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT status FROM job_steps
                WHERE job_id = %s AND step_type = 'assembly'
                """,
                (job_id,),
            )
            rows = cur.fetchall()
    return bool(rows) and all(
        row["status"] in {"succeeded", "failed", "cancelled", "skipped"} for row in rows
    )


def _quasts_terminal(job_id: str) -> bool:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT status FROM job_steps
                WHERE job_id = %s AND step_type = 'quast'
                """,
                (job_id,),
            )
            rows = cur.fetchall()
    return all(
        row["status"] in {"succeeded", "failed", "cancelled", "skipped"} for row in rows
    )


def _skip_step(step_id: str, reason: str) -> None:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE job_steps
                SET status = 'skipped', error = %s, completed_at = %s, updated_at = %s
                WHERE id = %s AND status IN ('pending', 'queued')
                """,
                (reason, utc_now(), utc_now(), step_id),
            )


def _fail_job(job_id: str, error: str) -> None:
    task_scheduler.finish_job(
        job_id, status="failed", error=error, skip_open_steps=True
    )
    _publish_and_archive(job_id)


def _finalize_job(job_id: str) -> None:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM jobs WHERE id = %s", (job_id,))
            job = cur.fetchone()
            cur.execute(
                """
                SELECT step_name, status FROM job_steps
                WHERE job_id = %s AND step_type = 'assembly'
                """,
                (job_id,),
            )
            assemblies = cur.fetchall()
    if job is None:
        return
    work = work_dir_for_job(job)
    payload = read_outcome(work)
    if payload is not None:
        status = finished_status(payload["exit_code"], work)
    else:
        successful = [
            row["step_name"] for row in assemblies if row["status"] == "succeeded"
        ]
        failed = [row["step_name"] for row in assemblies if row["status"] != "succeeded"]
        if not successful:
            status = "failed"
        elif failed:
            status = "partial_success"
        else:
            status = "succeeded"
    task_scheduler.finish_job(job_id, status=status)
    _publish_and_archive(job_id)


def _publish_and_archive(job_id: str) -> None:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM jobs WHERE id = %s", (job_id,))
            job = cur.fetchone()
    if job is None:
        return
    output_dir = Path(job["output_dir"])
    work = work_dir_for_job(job)
    if work.is_dir() and output_dir.name == "output":
        publish_work_to_output(work, output_dir)
        archived_dir = output_dir
    else:
        archived_dir = work if work.is_dir() else output_dir
    archive_path = archive_results_dir(job_id, archived_dir)
    if archive_path is None:
        return
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE jobs SET archive_path = %s, archived_at = %s WHERE id = %s",
                (str(archive_path), utc_now(), job_id),
            )
