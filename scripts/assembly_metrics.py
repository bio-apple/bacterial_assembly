"""组装指标行：名称、是否必填、缺失时的文字。"""

from __future__ import annotations

from dataclasses import dataclass


ABSENT_METRIC = "暂无数据"


@dataclass(frozen=True)
class AssemblyMetric:
    name: str
    required: bool


ASSEMBLY_METRICS: tuple[AssemblyMetric, ...] = (
    AssemblyMetric("# contigs", True),
    AssemblyMetric("Total length", True),
    AssemblyMetric("Largest contig", True),
    AssemblyMetric("N50", True),
    AssemblyMetric("L50", True),
    AssemblyMetric("GC (%)", True),
    AssemblyMetric("# N's per 100 kbp", False),
)

METRIC_NAMES = tuple(item.name for item in ASSEMBLY_METRICS)
REQUIRED_METRICS = tuple(item.name for item in ASSEMBLY_METRICS if item.required)
OPTIONAL_METRICS = tuple(item.name for item in ASSEMBLY_METRICS if not item.required)
