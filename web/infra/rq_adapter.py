"""RQ adapter: Redis queues, job fetch/delete/enqueue, delivery-holder liveness."""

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


def status_name(status) -> str:
    return str(getattr(status, "value", status) or "")


def worker_pid(worker_name: str) -> int | None:
    """Parse ``{role}-{pid}`` worker names from ``web.rq_worker``."""
    if not worker_name or "-" not in worker_name:
        return None
    suffix = worker_name.rsplit("-", 1)[-1]
    if not suffix.isdigit():
        return None
    return int(suffix)


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def heartbeat_is_fresh(job, max_age_seconds: int = 480) -> bool:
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
        return heartbeat_is_fresh(job)
    pid = worker_pid(worker_name)
    if pid is not None:
        return pid_alive(pid)
    return heartbeat_is_fresh(job)


def should_keep_existing_job(existing, *, step_status: str) -> bool:
    name = status_name(existing.get_status(refresh=True))
    if name in _TERMINAL_RQ_STATUSES:
        return False
    if name != "started":
        return True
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


def deliver(
    *,
    queue_name: str,
    func,
    step_id: str,
    rq_job_id: str,
    step_status: str,
    step_name: str | None,
    job_timeout: int = 86400,
):
    """Enqueue ``func(step_id)``, replacing terminal or orphan STARTED jobs."""
    target_queue = queue(queue_name)
    existing = target_queue.fetch_job(rq_job_id)
    if existing is not None:
        if should_keep_existing_job(existing, step_status=step_status):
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
            meta={"step_id": step_id, "step_name": step_name},
        )
    except Exception:
        existing = target_queue.fetch_job(rq_job_id)
        if existing is None:
            raise
        if should_keep_existing_job(existing, step_status=step_status):
            return existing
        raise


def invalidate_step_deliveries(step_id: str, *, attempts: range | None = None) -> int:
    """Best-effort delete RQ jobs for a work item (cancel path; DB remains authoritative)."""
    removed = 0
    attempt_range = attempts if attempts is not None else range(0, 8)
    for attempt in attempt_range:
        rq_job_id = "step-{}-{}".format(step_id, attempt)
        for queue_name in (ASSEMBLY_QUEUE, QC_QUEUE):
            try:
                existing = queue(queue_name).fetch_job(rq_job_id)
            except Exception:
                logger.exception(
                    "Could not fetch RQ job %s on %s during invalidate",
                    rq_job_id,
                    queue_name,
                )
                continue
            if existing is None:
                continue
            try:
                existing.delete(remove_from_queue=True)
                removed += 1
            except Exception:
                logger.exception(
                    "Could not delete RQ job %s on %s during invalidate",
                    rq_job_id,
                    queue_name,
                )
    return removed
