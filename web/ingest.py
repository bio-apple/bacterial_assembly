"""测序文件进入可分析状态：记录校验与配对检查编排。"""

from __future__ import annotations

from pathlib import Path

from web.errors import FASTQ_GZIP, FASTQ_RECORDS
from web.fastq_check import (
    FastqRecordError,
    check_fastq_records,
    check_read_pair,
    gzip_is_intact,
    write_validation,
)


def _is_gzip_path(path: Path) -> bool:
    return "".join(path.suffixes).lower().endswith(".gz")


def validate_upload_for_analysis(path: Path, *, log_dir: Path) -> None:
    """字节已齐的单文件：记录校验（gzip）通过后即为可分析。ValidateFastq 在流水线 fastp 之前运行。"""
    if not path.is_file() or path.is_symlink() or path.stat().st_size < 1:
        raise FastqRecordError(FASTQ_RECORDS)
    if not gzip_is_intact(path):
        write_validation(
            log_dir,
            "upload_record_check",
            {"ok": False, "gzip": "failed", "path": path.name},
            FASTQ_GZIP + "\n",
        )
        raise FastqRecordError(FASTQ_GZIP)
    write_validation(
        log_dir,
        "upload_record_check",
        {
            "ok": True,
            "gzip": "ok" if _is_gzip_path(path) else "not_gzip",
            "path": path.name,
        },
        "",
    )


def validate_job_input_validatefastq(
    r1: Path,
    r2: Path,
    check_command=None,
    *,
    log_dir: Path,
) -> None:
    """任务输入 R1/R2：各运行 ValidateFastq，任一失败则整步失败。"""
    for label, path in (("R1", r1), ("R2", r2)):
        sub = log_dir / label.lower()
        check_fastq_records(path, check_command, log_dir=sub)


def validate_read_pair_for_job(
    r1: Path,
    r2: Path,
    *,
    log_dir: Path,
) -> None:
    check_read_pair(r1, r2, log_dir)
