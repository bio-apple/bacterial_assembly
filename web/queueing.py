"""Compatibility facade: 工作项投递 lives in ``web.work_item_delivery``.

Callers may keep importing ``enqueue_step`` from here. Redis/RQ primitives live in
``web.rq_adapter`` (ADR-0002).
"""

from __future__ import annotations

from web import work_item_delivery
from web.rq_adapter import ASSEMBLY_QUEUE, QC_QUEUE
from web.work_item_delivery import deliver_step as enqueue_step

# Re-exports so older tests can patch ``web.queueing.mark_deliverable`` /
# ``web.queueing.task_lifecycle``.
mark_deliverable = work_item_delivery.mark_deliverable
task_lifecycle = work_item_delivery.task_lifecycle
deliver_step = enqueue_step

__all__ = [
    "enqueue_step",
    "deliver_step",
    "ASSEMBLY_QUEUE",
    "QC_QUEUE",
    "mark_deliverable",
    "task_lifecycle",
]
