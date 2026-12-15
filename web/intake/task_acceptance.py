"""任务受理出口: build AnalysisAcceptResult from PostgreSQL truth.

Reads jobs.status + first work item + undelivered 待投递记录. Does not guess
delivery from status alone (running ≠ delivered).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from web.infra.pg import connection

MSG_DELIVERY_PENDING = "任务已受理；工作项投递稍后自动重试。"
MSG_ADMISSION_DEFERRED = "任务已受理；当前延后准入，已在排队中。"


@dataclass(frozen=True)
class AnalysisAcceptResult:
    """HTTP-facing outcome after 分析任务目录已提交（任务受理）."""

    job_id: str
    status: str
    admission: str  # admitted | deferred
    delivery: str  # delivered | pending
    message: str | None = None

    def as_api_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "job": {"id": self.job_id, "status": self.status},
            "admission": self.admission,
            "delivery": self.delivery,
        }
        if self.message:
            payload["message"] = self.message
        return payload


def _first_work_item(cur, job_id: str) -> Mapping | None:
    cur.execute(
        """
        SELECT id, status, worker_type FROM job_steps
        WHERE job_id = %s AND step_name IN ('validatefastq', 'noop')
        ORDER BY CASE step_name WHEN 'validatefastq' THEN 0 ELSE 1 END
        LIMIT 1
        """,
        (job_id,),
    )
    return cur.fetchone()


def _has_undelivered_outbox(cur, job_id: str) -> bool:
    try:
        cur.execute(
            """
            SELECT 1 FROM step_delivery_outbox
            WHERE job_id = %s AND delivered_at IS NULL
            LIMIT 1
            """,
            (job_id,),
        )
        return cur.fetchone() is not None
    except Exception:
        return False


def build_accept_result(job_id: str) -> AnalysisAcceptResult:
    """Build 任务受理 outcome from PostgreSQL (not start_job heuristics)."""
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, status FROM jobs WHERE id = %s", (job_id,))
            job = cur.fetchone()
            if job is None:
                raise LookupError("unknown job {!r}".format(job_id))
            status = str(job["status"])
            first = _first_work_item(cur, job_id)
            undelivered = _has_undelivered_outbox(cur, job_id)

    first_status = str(first["status"]) if first else None
    # 已准入但首工作项仍 pending，或仍有待投递记录 → delivery pending
    delivery_pending = undelivered or first_status == "pending"

    if status == "running":
        if delivery_pending:
            return AnalysisAcceptResult(
                job_id=job_id,
                status=status,
                admission="admitted",
                delivery="pending",
                message=MSG_DELIVERY_PENDING,
            )
        return AnalysisAcceptResult(
            job_id=job_id,
            status=status,
            admission="admitted",
            delivery="delivered",
        )

    if status == "queued":
        message = MSG_DELIVERY_PENDING if undelivered else MSG_ADMISSION_DEFERRED
        return AnalysisAcceptResult(
            job_id=job_id,
            status=status,
            admission="deferred",
            delivery="pending",
            message=message,
        )

    return AnalysisAcceptResult(
        job_id=job_id,
        status=status,
        admission="deferred",
        delivery="pending" if delivery_pending else "delivered",
    )


def accept_result_for_existing(job: Mapping) -> AnalysisAcceptResult:
    """Idempotent replay: same PG truth path as fresh enqueue."""
    return build_accept_result(str(job["id"]))
