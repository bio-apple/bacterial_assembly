"""Planned pipeline steps for one bacterial assembly analysis task.

This is the plan skeleton for PostgreSQL job steps.
stages.json is the command-line adapter in stage_record; step statuses live in web.read_models.step_read_model.
"""

from __future__ import annotations

from scripts.length_scopes import LENGTH_SCOPES

ASSEMBLER_SOFTWARE = {
    "spades": "SPAdes",
    "unicycler": "Unicycler",
    "shovill": "Shovill",
    "megahit": "MEGAHIT",
}
QUAST_EVALUATIONS = tuple((item.id, item.label) for item in LENGTH_SCOPES)


def quast_stage_id(assembler: str, evaluation: str) -> str:
    return "{}:quast:{}".format(assembler, evaluation)


def _stage(
    stage_id: str,
    group: str,
    group_title: str,
    software: str,
    label: str,
    summary: str,
    kind: str,
) -> dict:
    return {
        "id": stage_id,
        "group": group,
        "group_title": group_title,
        "software": software,
        "label": label,
        "summary": summary,
        "kind": kind,
        "state": "waiting",
        "started_at": None,
        "finished_at": None,
        "updated_at": None,
        "percent": None,
        "detail": None,
    }


def planned_stages(assemblers: list[str]) -> list[dict]:
    stages = [
        _stage(
            "validatefastq",
            "validatefastq",
            "ValidateFastq",
            "ValidateFastq",
            "R1 / R2",
            "ValidateFastq",
            "validatefastq",
        ),
        _stage("fastp", "fastp", "fastp", "fastp", "质量过滤", "质量过滤", "fastp"),
    ]
    for name in assemblers:
        software = ASSEMBLER_SOFTWARE.get(name)
        if software is None:
            raise ValueError("unknown assembler: {}".format(name))
        stages.append(
            _stage(
                name,
                name,
                software,
                software,
                "组装",
                "{} · 组装".format(software),
                "assembly",
            )
        )
        for evaluation, evaluation_label in QUAST_EVALUATIONS:
            stages.append(
                _stage(
                    quast_stage_id(name, evaluation),
                    name,
                    software,
                    "QUAST",
                    evaluation_label,
                    "{} · QUAST {}".format(software, evaluation_label),
                    "quast",
                )
            )
    stages.append(
        _stage(
            "comparison",
            "comparison",
            "分析汇总",
            "分析汇总",
            "写出 comparison.tsv",
            "分析汇总",
            "comparison",
        )
    )
    return stages
