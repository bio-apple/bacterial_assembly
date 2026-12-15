"""Sample profile fields for read-side presentation."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

SAMPLE_FIELD_LABELS = (
    ("display_name", "样本名称"),
    ("species_name", "菌种名称"),
    ("strain_code", "菌株编号"),
    ("sample_type", "样本类型"),
    ("submitter", "送检单位"),
    ("collected_on", "采样日期"),
    ("notes", "备注"),
)


def display_value(value) -> str:
    if value is None or value == "":
        return "暂无数据"
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def sample_field_rows(sample_code: str, row: Mapping | None) -> list[dict]:
    rows = [{"key": "样本编号", "value": sample_code}]
    source = row or {}
    for column, label in SAMPLE_FIELD_LABELS:
        rows.append({"key": label, "value": display_value(source.get(column))})
    return rows
