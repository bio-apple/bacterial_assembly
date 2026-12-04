"""长度口径：标识、阈值、FASTA 名、QUAST 目录和标签。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

if __package__:
    from .assembly_outcome import ASSEMBLER_OUTPUTS
else:
    from assembly_outcome import ASSEMBLER_OUTPUTS


@dataclass(frozen=True)
class LengthScope:
    id: str
    label: str
    min_bp: int | None
    quast_subdir: str
    fasta_name: str | None
    log_label: str
    note: str
    caption: str


LENGTH_SCOPES: tuple[LengthScope, ...] = (
    LengthScope(
        id="original",
        label="原始组装",
        min_bp=None,
        quast_subdir="",
        fasta_name=None,
        log_label="original",
        note="这次选择的组装方法的原始组装。不包含按长度筛过的 contig。",
        caption="指标名称与 comparison.tsv 的列一致。某个所选组装方法没有对应行时，记为无记录。",
    ),
    LengthScope(
        id="gt500",
        label=">500 bp",
        min_bp=500,
        quast_subdir="gt500bp",
        fasta_name="contigs_gt500bp.fasta",
        log_label=">500 bp",
        note="只评估长度大于 500 bp 的 contig。这一档不和原始组装放在同一张表里。",
        caption="数字来自这一档的 QUAST 报告。没有达到阈值时，记为「没有达到阈值的 contig」。",
    ),
    LengthScope(
        id="gt1000",
        label=">1000 bp",
        min_bp=1000,
        quast_subdir="gt1000bp",
        fasta_name="contigs_gt1000bp.fasta",
        log_label=">1000 bp",
        note="只评估长度大于 1000 bp 的 contig。这一档不和原始组装放在同一张表里。",
        caption="数字来自这一档的 QUAST 报告。没有达到阈值时，记为「没有达到阈值的 contig」。",
    ),
)

_BY_ID = {item.id: item for item in LENGTH_SCOPES}


def length_scope(scope_id: str) -> LengthScope:
    try:
        return _BY_ID[scope_id]
    except KeyError:
        raise KeyError(scope_id) from None


def filtered_scopes() -> tuple[LengthScope, ...]:
    return tuple(item for item in LENGTH_SCOPES if item.min_bp is not None)


def fasta_name(method: str, item: LengthScope) -> str:
    if item.fasta_name is not None:
        return item.fasta_name
    return ASSEMBLER_OUTPUTS[method]


def scope_fasta(outdir: Path, method: str, item: LengthScope) -> Path:
    return outdir / "assemblies" / method / fasta_name(method, item)


def scope_quast_dir(outdir: Path, method: str, item: LengthScope) -> Path:
    base = outdir / "quast" / method
    if item.quast_subdir:
        return base / item.quast_subdir
    return base


def contig_path(outdir: Path, method: str) -> Path:
    return scope_fasta(outdir, method, length_scope("original"))


def filtered_contig_paths(outdir: Path, method: str) -> tuple[Path, Path]:
    paths = tuple(scope_fasta(outdir, method, item) for item in filtered_scopes())
    if len(paths) != 2:
        raise RuntimeError("expected two filtered length scopes")
    return paths[0], paths[1]


def assembly_relative(method: str, item: LengthScope) -> str:
    return "assemblies/{}/{}".format(method, fasta_name(method, item))


def quast_report_relative(method: str, item: LengthScope) -> str:
    if item.quast_subdir:
        return "quast/{}/{}/report.tsv".format(method, item.quast_subdir)
    return "quast/{}/report.tsv".format(method)
