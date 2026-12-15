"""Optional sample and sequencing-batch text submitted with a new analysis."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

SAMPLE_TEXT_FIELDS = (
    ("display_name", "样本名称", 200),
    ("species_name", "菌种名称", 200),
    ("strain_code", "菌株编号", 200),
    ("sample_type", "样本类型", 200),
    ("submitter", "送检单位", 200),
    ("notes", "备注", 500),
)
BATCH_TEXT_FIELDS = (
    ("batch_label", "测序批次", 200),
    ("platform", "测序平台", 200),
)
def _optional_text(value, label: str, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("{}包含不支持的字符。".format(label))
    text = value.strip()
    if not text:
        return None
    if len(text) > limit:
        raise ValueError("{}过长。".format(label))
    return text


def _fields(form: Mapping, specs) -> dict:
    return {
        column: _optional_text(form.get(column, ""), label, limit)
        for column, label, limit in specs
    }


def parse_sample_profile(form: Mapping) -> dict:
    profile = _fields(form, SAMPLE_TEXT_FIELDS)
    raw = form.get("collected_on", "")
    if raw is None or not isinstance(raw, str) or "\x00" in raw:
        raise ValueError("采样日期包含不支持的字符。")
    text = raw.strip()
    if not text:
        profile["collected_on"] = None
    else:
        try:
            profile["collected_on"] = datetime.strptime(text, "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("采样日期不正确。") from None
    return profile


def parse_batch_note(form: Mapping) -> dict:
    return _fields(form, BATCH_TEXT_FIELDS)
