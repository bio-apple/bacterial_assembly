"""首页读模型：近 14 天提交、状态分布与流水线现状。只读真实任务与步骤记录。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta
from typing import ContextManager

from web.http.api_contract import JOB_STATUS_LABELS, JOB_STATUSES
from web.infra.pg import execute

CHART_DAYS = 14
ACTIVE_STATUSES = ("queued", "running", "cancelling")

# 流水线站点：与 scripts/pipeline_plan.py 里每个步骤的 kind 对应，顺序即执行顺序。
STATIONS = (
    ("validatefastq", "ValidateFastq", "校验 R1 / R2"),
    ("fastp", "fastp", "质量过滤"),
    ("assembly", "组装", "所选组装方法"),
    ("quast", "QUAST", "组装评估"),
    ("summary", "分析汇总", "写出比较表"),
)


def _as_datetime(value: datetime | str) -> datetime:
    # The driver hands timestamptz back as ISO text ("...Z").
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value


def bucket_daily(
    created: list[datetime | str], *, today: date, days: int = CHART_DAYS
) -> list[dict]:
    """按本地日期统计最近 ``days`` 天（含今天）每天的提交数，缺的日子记 0。"""
    start = today - timedelta(days=days - 1)
    counts = {start + timedelta(days=offset): 0 for offset in range(days)}
    for raw in created:
        stamp = _as_datetime(raw)
        local_day = stamp.astimezone().date() if stamp.tzinfo else stamp.date()
        if local_day in counts:
            counts[local_day] += 1
    return [
        {"date": day.isoformat(), "label": day.strftime("%m-%d"), "count": count}
        for day, count in counts.items()
    ]


def daily_submissions(
    connection: Callable[[], ContextManager],
    owner: str,
    *,
    today: date | None = None,
    days: int = CHART_DAYS,
) -> list[dict]:
    today = today or datetime.now().astimezone().date()
    with connection() as db:
        rows = execute(
            db,
            "SELECT created_at FROM jobs WHERE owner = %s "
            "AND created_at >= now() - make_interval(days => %s)",
            (owner, days + 1),
        ).fetchall()
    return bucket_daily([row["created_at"] for row in rows], today=today, days=days)


def bar_chart(series: list[dict], *, width: int = 560, height: int = 150) -> dict:
    """柱图几何：全部用 SVG 属性表达（CSP 不允许内联 style）。"""
    top, bottom, side = 22, 22, 8
    plot = height - top - bottom
    peak = max((item["count"] for item in series), default=0)
    slot = (width - 2 * side) / max(len(series), 1)
    bar_width = round(slot * 0.62, 2)
    bars = []
    for index, item in enumerate(series):
        bar_height = round(plot * item["count"] / peak, 2) if peak else 0
        bars.append(
            {
                "x": round(side + slot * index + (slot - bar_width) / 2, 2),
                "y": round(top + plot - bar_height, 2),
                "width": bar_width,
                "height": bar_height if bar_height else 2,
                "empty": item["count"] == 0,
                "count": item["count"],
                "label": item["label"],
                "date": item["date"],
                "label_x": round(side + slot * index + slot / 2, 2),
            }
        )
    return {
        "width": width,
        "height": height,
        "baseline": top + plot,
        "label_y": height - 6,
        "count_dy": -5,
        "bars": bars,
        "total": sum(item["count"] for item in series),
        "peak": peak,
        "days": len(series),
    }


def status_distribution(counts: Mapping[str, int]) -> dict:
    """状态堆叠条：每段的 x 与宽度按 100 为总宽，没有任务时不画段。"""
    total = sum(counts.get(status, 0) for status in JOB_STATUSES)
    segments = []
    cursor = 0.0
    for status in JOB_STATUSES:
        count = counts.get(status, 0)
        if not count:
            continue
        width = round(count * 100 / total, 3)
        segments.append(
            {
                "status": status,
                "label": JOB_STATUS_LABELS.get(status, status),
                "count": count,
                "percent": round(count * 100 / total),
                "x": round(cursor, 3),
                "width": width,
            }
        )
        cursor += width
    return {"total": total, "segments": segments}


def pipeline_stations(
    connection: Callable[[], ContextManager], owner: str
) -> list[dict]:
    """当前账号处于活动状态的任务里，正在各个流水线站点执行的任务数。"""
    with connection() as db:
        rows = execute(
            db,
            """
            SELECT s.step_type, COUNT(DISTINCT s.job_id) AS jobs
            FROM job_steps s
            JOIN jobs j ON j.id = s.job_id
            WHERE j.owner = %s AND j.status = ANY(%s) AND s.status = 'running'
            GROUP BY s.step_type
            """,
            (owner, list(ACTIVE_STATUSES)),
        ).fetchall()
    running = {row["step_type"]: row["jobs"] for row in rows}
    return [
        {"id": step_type, "label": label, "note": note, "running": running.get(step_type, 0)}
        for step_type, label, note in STATIONS
    ]
