"""Shared HTTP JSON contract constants (P0-03 / ADR-0006).

Single source for 任务状态 / 上传状态 / 业务错误码 strings used by Web and docs.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

# --- 任务状态 (CONTEXT: 任务状态 / 部分完成) ---

JOB_STATUS = {
    "QUEUED": "queued",
    "RUNNING": "running",
    "CANCELLING": "cancelling",
    "SUCCEEDED": "succeeded",
    "PARTIAL_SUCCESS": "partial_success",
    "FAILED": "failed",
    "CANCELLED": "cancelled",
}

JOB_STATUSES = tuple(JOB_STATUS.values())

JOB_STATUS_LABELS = {
    "queued": "排队中",
    "running": "分析中",
    "cancelling": "取消中",
    "cancelled": "已取消",
    "succeeded": "已完成",
    "partial_success": "部分完成",
    "failed": "失败",
}

FINISHED_JOB_STATUSES = (
    JOB_STATUS["SUCCEEDED"],
    JOB_STATUS["PARTIAL_SUCCESS"],
    JOB_STATUS["FAILED"],
    JOB_STATUS["CANCELLED"],
)

# --- 上传状态 ---

UPLOAD_STATUS = {
    "PENDING": "pending",
    "UPLOADING": "uploading",
    "COMPLETED": "completed",
    "FAILED": "failed",
    "CONSUMED": "consumed",
}

UPLOAD_STATUSES = tuple(UPLOAD_STATUS.values())

UPLOAD_STATUS_LABELS = {
    "pending": "待上传",
    "uploading": "上传中",
    "completed": "已完成",
    "failed": "失败",
    "consumed": "已用于分析",
}

# --- 任务受理机读字段 ---

ADMISSION = {"ADMITTED": "admitted", "DEFERRED": "deferred"}
DELIVERY = {"DELIVERED": "delivered", "PENDING": "pending"}

# --- 业务错误码（字符串；与 fail()/AnalysisIntakeError 对齐，不发明新码）---

ERROR_CODES = (
    "authentication_required",
    "must_change_password",
    "parameter_invalid",
    "path_rejected",
    "not_found",
    "forbidden",
    "conflict",
    "fastq_invalid",
    "checksum_mismatch",
    "upload_failed",
    "upload_incomplete",
    "upload_invalid",
    "disk_full",
    "resource_unavailable",
    "cancel_rejected",
    "cancel_failed",
    "cancel_incomplete",
    "delete_blocked",
    "delete_failed",
    "internal_error",
)

_REQUEST_ID_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{7,127}$"
)


def new_request_id() -> str:
    return str(uuid.uuid4())


def normalize_request_id(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = raw.strip()
    if not value or not _REQUEST_ID_RE.fullmatch(value):
        return None
    return value


def job_status_label(status: str) -> str:
    return JOB_STATUS_LABELS.get(status, status)


def upload_status_label(status: str) -> str:
    return UPLOAD_STATUS_LABELS.get(status, status)


def attach_meta(payload: dict[str, Any], request_id: str | None) -> dict[str, Any]:
    """Ensure success/error JSON may carry meta.request_id without wrapping data."""
    if not request_id:
        return payload
    meta = dict(payload.get("meta") or {})
    meta["request_id"] = request_id
    out = dict(payload)
    out["meta"] = meta
    return out
