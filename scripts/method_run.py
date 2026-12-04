"""一次组装方法运行：组装、按长度口径过滤、三个口径的 QUAST。

CLI 与 RQ 各自记录结果。入队顺序不在这里。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from scripts.length_scopes import (
    LENGTH_SCOPES,
    LengthScope,
    contig_path,
    filtered_contig_paths,
    scope_fasta,
    scope_quast_dir,
)


@dataclass(frozen=True)
class ToolCall:
    script: str
    arguments: list[str]


def assembly_call(
    method: str,
    outdir: Path,
    r1: Path,
    r2: Path,
    *,
    kmers: str | None,
    careful: bool,
) -> ToolCall:
    arguments = [
        "--r1",
        str(r1),
        "--r2",
        str(r2),
        "--outdir",
        str(outdir / "assemblies" / method),
    ]
    if method == "spades":
        if kmers:
            arguments += ["--kmers", kmers]
        if careful:
            arguments.append("--careful")
    return ToolCall("run_{}.py".format(method), arguments)


def filter_call(outdir: Path, method: str) -> ToolCall:
    filtered_500, filtered_1000 = filtered_contig_paths(outdir, method)
    arguments = [
        "--input",
        str(contig_path(outdir, method)),
        "--gt500",
        str(filtered_500),
        "--gt1000",
        str(filtered_1000),
    ]
    return ToolCall("filter_contigs.py", arguments)


def run_filtered_assembly(
    method: str,
    outdir: Path,
    r1: Path,
    r2: Path,
    *,
    kmers: str | None,
    careful: bool,
    execute: Callable[[ToolCall], None],
    on_filter=None,
) -> None:
    execute(assembly_call(method, outdir, r1, r2, kmers=kmers, careful=careful))
    if on_filter is not None:
        on_filter()
    execute(filter_call(outdir, method))


def run_scope_evaluations(
    method: str,
    outdir: Path,
    execute: Callable[[ToolCall], None],
    *,
    on_skip: Callable[[LengthScope], None] | None = None,
    on_before: Callable[[LengthScope], None] | None = None,
    on_success: Callable[[LengthScope], None] | None = None,
    on_failure: Callable[[LengthScope, BaseException], None] | None = None,
) -> int:
    failures = 0
    for item in LENGTH_SCOPES:
        fasta = scope_fasta(outdir, method, item)
        try:
            if not fasta.is_file() or fasta.stat().st_size == 0:
                if on_skip is not None:
                    on_skip(item)
                continue
            if on_before is not None:
                on_before(item)
            execute(
                ToolCall(
                    "run_quast.py",
                    [
                        "--contigs",
                        str(fasta),
                        "--outdir",
                        str(scope_quast_dir(outdir, method, item)),
                    ],
                )
            )
        except Exception as error:
            failures += 1
            if on_failure is not None:
                on_failure(item, error)
            continue
        if on_success is not None:
            on_success(item)
    return failures


def finished_method_outcome(
    selected: list[str],
    successful: list[str],
) -> tuple[list[str], list[str], str, int]:
    ok_names = set(successful)
    ok = [name for name in selected if name in ok_names]
    failed = [name for name in selected if name not in ok_names]
    if not ok:
        return ok, failed, "failed", 1
    if failed:
        return ok, failed, "partial_success", 3
    return ok, failed, "succeeded", 0
