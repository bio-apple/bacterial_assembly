"""RQ job callables for assembly and QC workers."""

from __future__ import annotations

import logging
import os
import socket
import threading

from scripts.resource_budget import read_runtime_limits
from web.tasks.orchestrator import on_step_finished
from web.tasks import step_runners
from web.tasks.step_store import (
    abandon_timeout_running_steps,
    claim_step,
    finish_step,
    heartbeat_job,
    heartbeat_step_lease,
    is_infra_error,
)
from web.tasks.task_cancel import job_is_cancelling as job_cancel_requested
from web.tasks.task_lifecycle import LEASE_TTL_SECONDS

logger = logging.getLogger(__name__)

_HEARTBEAT_SECONDS = max(15, LEASE_TTL_SECONDS // 6)


def worker_id() -> str:
    return "{}:{}".format(socket.gethostname(), os.getpid())


def _lease_heartbeat_loop(step_id: str, job_id: str, owner: str, stop: threading.Event) -> None:
    while not stop.wait(_HEARTBEAT_SECONDS):
        try:
            heartbeat_job(job_id, owner)
            heartbeat_step_lease(step_id, owner)
        except Exception:
            logger.exception("Lease heartbeat failed for step %s", step_id)


def _apply_resource_env(job: dict) -> None:
    try:
        budget = read_runtime_limits()
        memory_gib = int(budget["method_memory_gib"])
    except (RuntimeError, TypeError, ValueError, KeyError):
        memory_gib = None
    threads = int(job.get("threads") or 1)
    os.environ["_ASSEMBLY_ASSIGNED_THREADS"] = str(threads)
    os.environ["_ASSEMBLY_JOB_ID"] = str(job["id"])
    if memory_gib is not None:
        os.environ["_ASSEMBLY_METHOD_MEMORY_GIB"] = str(memory_gib)
        job["_memory_gib"] = memory_gib


def _abandon_timeout_into_task_flow() -> None:
    """Timeout abandon → failed (not断点续跑; see web.tasks.job_recovery)."""
    for stale_id in abandon_timeout_running_steps():
        on_step_finished(stale_id, "failed")


def _advance_after_terminal(step_id: str, terminal_status: str) -> None:
    """Advance successors; never rewrite an already-recorded terminal step."""
    try:
        on_step_finished(step_id, terminal_status)
    except Exception:
        logger.exception(
            "Could not advance after step %s reached %s; delivery compensation may heal",
            step_id,
            terminal_status,
        )


def _run_claimed(step_id: str, expected_worker_type: str) -> str:
    _abandon_timeout_into_task_flow()
    claimed = claim_step(step_id, worker_id())
    if claimed is None:
        return "skipped"
    if claimed.get("worker_type") and claimed["worker_type"] != expected_worker_type:
        finish_step(
            step_id,
            status="failed",
            error="step worker_type {} does not match {}".format(
                claimed.get("worker_type"), expected_worker_type
            ),
        )
        _advance_after_terminal(step_id, "failed")
        return "failed"
    wid = worker_id()
    job_id = str(claimed["job_id"])
    heartbeat_job(job_id, wid)
    heartbeat_step_lease(step_id, wid)
    stop_hb = threading.Event()
    hb_thread = threading.Thread(
        target=_lease_heartbeat_loop,
        args=(step_id, job_id, wid, stop_hb),
        name="lease-hb-{}".format(step_id[:8]),
        daemon=True,
    )
    hb_thread.start()
    job = step_runners.load_job(job_id)
    _apply_resource_env(job)
    os.environ["_ASSEMBLY_STEP_ID"] = str(step_id)
    os.environ["_ASSEMBLY_STEP_NAME"] = str(claimed.get("step_name") or "")
    try:
        if job_cancel_requested(job_id):
            finish_step(step_id, status="cancelled", error="job cancelled")
            _advance_after_terminal(step_id, "cancelled")
            return "cancelled"
        step_type = claimed["step_type"]
        if step_type == "noop":
            pass
        elif step_type == "validatefastq":
            step_runners.run_validatefastq_step(job, claimed)
        elif step_type == "fastp":
            step_runners.run_fastp_step(job, claimed)
        elif step_type == "assembly":
            step_runners.run_assembly_step(job, claimed)
        elif step_type == "quast":
            step_runners.run_quast_step(job, claimed)
        elif step_type == "summary":
            step_runners.run_summary_step(job, claimed)
        else:
            raise RuntimeError("unknown step_type {}".format(step_type))
        if job_cancel_requested(job_id):
            finish_step(step_id, status="cancelled", error="job cancelled")
            _advance_after_terminal(step_id, "cancelled")
            return "cancelled"
        finish_step(step_id, status="succeeded", exit_code=0)
    except Exception as error:  # noqa: BLE001
        message = "{}".format(error)
        finish_step(step_id, status="failed", error=message, exit_code=1)
        _advance_after_terminal(step_id, "failed")
        if is_infra_error(message):
            raise
        return "failed"
    finally:
        stop_hb.set()
        hb_thread.join(timeout=1.0)
    _advance_after_terminal(step_id, "succeeded")
    return "succeeded"


def run_qc_step(step_id: str) -> str:
    return _run_claimed(step_id, "qc")


def run_assembly_step(step_id: str) -> str:
    return _run_claimed(step_id, "assembly")
