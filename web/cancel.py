"""Compatibility shim — prefer ``web.task_cancel``."""

from web.task_cancel import (
    CANCELLABLE_STATUSES,
    STOP_FAILED_PREFIX,
    CancelOutcome,
    cancel_rq_job,
    job_is_cancelling,
    job_row_is_cancelling,
    request_cancel,
    stop_job_containers,
    _stop_containers,
)

__all__ = [
    "CANCELLABLE_STATUSES",
    "STOP_FAILED_PREFIX",
    "CancelOutcome",
    "cancel_rq_job",
    "job_is_cancelling",
    "job_row_is_cancelling",
    "request_cancel",
    "stop_job_containers",
    "_stop_containers",
]
