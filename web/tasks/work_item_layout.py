"""工作项 on-disk layout: paths owned by each work-item writer."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from web.infra.job_paths import work_dir_for_job

logger = logging.getLogger(__name__)


def work_item_output_paths(job: dict, step: dict) -> list[Path]:
    """Paths one work item may write; safe to delete before整项重做."""
    work = work_dir_for_job(job)
    step_type = step.get("step_type") or ""
    if step_type == "validatefastq":
        return [work / "logs" / "validatefastq", work / "logs" / "validatefastq.log"]
    if step_type == "fastp":
        return [work / "fastp"]
    if step_type == "assembly":
        method = step.get("software") or step.get("step_name") or ""
        return [
            work / "assemblies" / method,
            work / "logs" / "{}.log".format(method),
            work / "logs" / "{}.versions.txt".format(method),
        ]
    if step_type == "quast":
        method = (step.get("software") or "").removeprefix("quast:")
        name = step.get("step_name") or ""
        if not method:
            method = name.split(":", 1)[1] if name.startswith("quast:") else name
        # One QUAST work item owns the whole method tree under quast/.
        return [work / "quast" / method]
    if step_type == "summary":
        return [work / "comparison.tsv", work / "assembly_outcome.json"]
    return []


def clear_work_item_outputs(job: dict, step: dict) -> None:
    for path in work_item_output_paths(job, step):
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        elif path.exists() or path.is_symlink():
            try:
                path.unlink()
            except OSError:
                logger.warning("Could not remove interrupted work-item path %s", path)
