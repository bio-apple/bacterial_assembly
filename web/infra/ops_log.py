"""Append stable ops correlation fields to log messages (key=value)."""

from __future__ import annotations

import logging
from typing import Any

_FIELD_ORDER = (
    "request_id",
    "job_id",
    "step_id",
    "admission",
    "delivery",
    "reason",
    "from_status",
    "to_status",
    "actor",
)


def format_ops_fields(**fields: Any) -> str:
    parts: list[str] = []
    for key in _FIELD_ORDER:
        value = fields.get(key)
        if value is None or value == "":
            continue
        parts.append("{}={}".format(key, value))
    for key, value in fields.items():
        if key in _FIELD_ORDER or value is None or value == "":
            continue
        parts.append("{}={}".format(key, value))
    return " ".join(parts)


def ops_log(
    logger: logging.Logger,
    level: int,
    message: str,
    *args: Any,
    **fields: Any,
) -> None:
    suffix = format_ops_fields(**fields)
    if suffix:
        message = "{} {}".format(message, suffix)
    logger.log(level, message, *args)
