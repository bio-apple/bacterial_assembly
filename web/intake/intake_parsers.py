"""Intake form/parameter parsers and AnalysisIntakeError."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

from web.intake.submission_contract import kmer_text_valid, sample_id_valid


class AnalysisIntakeError(Exception):
    """Domain failure during 分析任务创建; HTTP adapters map ``code`` / ``status``."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def checksum_or_none(value) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value):
        return value
    return None


def parse_assembler_order(
    selected: Sequence[str],
    order_raw: str,
    *,
    allowed: Sequence[str],
) -> list[str]:
    from web.http.messages import parameter_message

    if not selected or any(item not in allowed for item in selected):
        raise AnalysisIntakeError(
            "parameter_invalid",
            parameter_message("请至少选择一种组装方法。"),
        )
    if len(set(selected)) != len(selected):
        raise AnalysisIntakeError(
            "parameter_invalid",
            parameter_message("同一种组装方法不能选择两次。"),
        )
    try:
        assembler_list = json.loads(order_raw or "[]")
    except json.JSONDecodeError as error:
        raise AnalysisIntakeError(
            "parameter_invalid",
            parameter_message("组装方法的顺序不正确。"),
        ) from error
    if (
        not isinstance(assembler_list, list)
        or any(item not in allowed for item in assembler_list)
        or any(not isinstance(item, str) for item in assembler_list)
        or len(assembler_list) != len(selected)
        or set(assembler_list) != set(selected)
    ):
        raise AnalysisIntakeError(
            "parameter_invalid",
            parameter_message("组装方法的顺序与所选工具不一致。"),
        )
    return list(assembler_list)


def parse_sample_name(sample: str) -> str:
    from web.http.messages import parameter_message

    if not sample_id_valid(sample):
        raise AnalysisIntakeError(
            "parameter_invalid",
            parameter_message("样本编号包含不支持的字符。"),
        )
    return sample


def parse_spades_options(
    assembler_list: Sequence[str],
    kmers_text: str,
    careful: bool,
) -> tuple[str, bool]:
    from web.http.messages import PARAMETER_KMER, parameter_message

    kmers_text = (kmers_text or "").strip()
    if kmers_text and "spades" not in assembler_list:
        raise AnalysisIntakeError(
            "parameter_invalid",
            parameter_message("使用 SPAdes 参数时必须选择 SPAdes。"),
        )
    if kmers_text and not kmer_text_valid(kmers_text):
        raise AnalysisIntakeError("parameter_invalid", PARAMETER_KMER)
    if careful and "spades" not in assembler_list:
        raise AnalysisIntakeError(
            "parameter_invalid",
            parameter_message("使用 SPAdes 参数时必须选择 SPAdes。"),
        )
    return kmers_text, bool(careful)


