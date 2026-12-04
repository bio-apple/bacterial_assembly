"""RQ queue helpers."""

from __future__ import annotations

import logging
import os
from functools import lru_cache

ASSEMBLY_QUEUE = "assembly"
QC_QUEUE = "qc"

logger = logging.getLogger(__name__)

_TERMINAL_RQ_STATUSES = frozenset({"finished", "failed", "stopped", "canceled"})


def redis_url() -> str:
    url = os.environ.get("REDIS_URL", "").strip()
    if not url:
        raise RuntimeError("REDIS_URL is not set")
    return url


@lru_cache(maxsize=1)
def redis_connection():
    try:
        from redis import Redis
    except ImportError as error:
        raise RuntimeError("redis package is required; pip install redis") from error
    return Redis.from_url(redis_url())


def queue(name: str):
    try:
        from rq import Queue
    except ImportError as error:
        raise RuntimeError("rq package is required; pip install rq") from error
    return Queue(name, connection=redis_connection())


def _status_name(status) -> str:
    return str(getattr(status, "value", status) or "")


def _worker_pid(worker_name: str) -> int | None:
    if not worker_name or "-" not in worker_name:
        return None
    suffix = worker_name.rsplit("-", 1)[-1]
    if not suffix.isdigit():
        return None
    return int(suffix)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _heartbeat_is_fresh(job, max_age_seconds: int = 480) -> bool:
    """Fallback when worker name has no PID (claim window / nonstandard names)."""
    from datetime import datetime, timezone

    hb = getattr(job, "last_heartbeat", None)
    if hb is None:
        return False
    if hb.tzinfo is None:
        hb = hb.replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - hb).total_seconds()
    return age <= max_age_seconds


def started_delivery_holder_alive(job) -> bool:
    """True when an RQ STARTED delivery still has a living holder."""
    worker_name = (getattr(job, "worker_name", None) or "").strip()
    if not worker_name:
        return _heartbeat_is_fresh(job)
    pid = _worker_pid(worker_name)
    if pid is not None:
        return _pid_alive(pid)
    return _heartbeat_is_fresh(job)


def _should_keep_existing_rq_job(existing, *, step_status: str) -> bool:
    status_name = _status_name(existing.get_status(refresh=True))
    if status_name in _TERMINAL_RQ_STATUSES:
        return False
    if status_name != "started":
        return True
    # STARTED: keep only if PG still running or a live worker holds the delivery.
    if step_status == "running":
        return True
    if started_delivery_holder_alive(existing):
        return True
    logger.warning(
        "Discarding orphan STARTED RQ delivery %s (worker=%s)",
        getattr(existing, "id", None),
        getattr(existing, "worker_name", None),
    )
    return False


def enqueue_step(step_id: str, worker_type: str, *, job_timeout: int = 86400):
    """入队工作项: mark the step queued in PostgreSQL and deliver it on Redis/RQ."""
    from web import rq_jobs
    from web.step_store import enqueue_ready

    step = enqueue_ready(step_id)
    step_status = str(step.get("status") or "")
    if step_status in {"running", "succeeded", "cancelled", "skipped"}:
        return None
    if worker_type == "assembly":
        qname = ASSEMBLY_QUEUE
        func = rq_jobs.run_assembly_step
    elif worker_type == "qc":
        qname = QC_QUEUE
        func = rq_jobs.run_qc_step
    else:
        raise ValueError("worker_type must be assembly or qc")
    rq_job_id = "step-{}-{}".format(step_id, step.get("attempt") or 0)
    target_queue = queue(qname)
    existing = target_queue.fetch_job(rq_job_id)
    if existing is not None:
        if _should_keep_existing_rq_job(existing, step_status=step_status):
            return existing
        existing.delete(remove_from_queue=True)
    try:
        return target_queue.enqueue(
            func,
            step_id,
            job_id=rq_job_id,
            job_timeout=job_timeout,
            result_ttl=86400,
            failure_ttl=86400,
            meta={"step_id": step_id, "step_name": step.get("step_name")},
        )
    except Exception:
        existing = target_queue.fetch_job(rq_job_id)
        if existing is None:
            raise
        if _should_keep_existing_rq_job(existing, step_status=step_status):
            return existing
        raise
