"""Shared catalog helpers for HTML and JSON catalog routes (no Flask)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ContextManager

from web.infra.pg import execute

SORT_CHOICES = (
    ("created", "提交时间"),
    ("started", "起始时间"),
    ("completed", "结束时间"),
    ("runtime", "运行时间"),
)


def module_usage(
    connection: Callable[[], ContextManager],
    owner: str,
) -> dict[str, dict[str, Any]]:
    with connection() as db:
        rows = execute(
            db,
            "SELECT module_id, "
            "COUNT(*) FILTER (WHERE status = 'queued') AS queued, "
            "COUNT(*) FILTER (WHERE status = 'running') AS running, "
            "COUNT(*) FILTER (WHERE status = 'cancelling') AS cancelling, "
            "MAX(created_at) AS last_used_at "
            "FROM jobs WHERE owner = %s GROUP BY module_id",
            (owner,),
        ).fetchall()
    return {
        row["module_id"]: {
            "queued": row["queued"],
            "running": row["running"],
            "cancelling": row["cancelling"],
            "last_used_at": row["last_used_at"],
        }
        for row in rows
    }


def owned_sample_names(
    connection: Callable[[], ContextManager],
    owner: str,
) -> list[str]:
    with connection() as db:
        rows = execute(
            db,
            "SELECT name FROM samples WHERE owner = %s ORDER BY name",
            (owner,),
        ).fetchall()
    return [row["name"] for row in rows]
