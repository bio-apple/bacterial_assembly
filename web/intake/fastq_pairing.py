"""Filename-based R1/R2 配对推断 (CONTEXT: 配对推断)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from web.intake.submission_contract import SAMPLE_ID_MAX_LENGTH
from web.intake.submission_contract import sample_id_valid as _contract_sample_id_valid
from web.intake.upload_io import FASTQ_SUFFIXES

_EXT_RE = re.compile(
    r"\.(?:fastq\.gz|fq\.gz|fastq|fq)$",
    re.IGNORECASE,
)
# Prefer Illumina-style _R1_001 / _R2 before bare _1/_2.
_MATE_R_RE = re.compile(r"^(.*)_(R[12])(?:_001)?$", re.IGNORECASE)
_MATE_NUM_RE = re.compile(r"^(.*)_([12])$")


@dataclass(frozen=True)
class PairedFastqFiles:
    """One inferred R1/R2 filename pair (not content-level 配对检查)."""

    sample_id: str
    stem: str
    r1_name: str
    r2_name: str


@dataclass(frozen=True)
class PairingResult:
    pairs: tuple[PairedFastqFiles, ...]
    unpaired: tuple[str, ...]
    ambiguous: tuple[str, ...]


def strip_fastq_extension(filename: str) -> str | None:
    name = (filename or "").strip()
    if not name or not _EXT_RE.search(name):
        return None
    return _EXT_RE.sub("", name)


def classify_mate(stem: str) -> tuple[str, str] | None:
    """Return (pair_key, 'R1'|'R2') or None."""
    match = _MATE_R_RE.fullmatch(stem)
    if match:
        return match.group(1), match.group(2).upper()
    match = _MATE_NUM_RE.fullmatch(stem)
    if match:
        return match.group(1), "R1" if match.group(2) == "1" else "R2"
    return None


def default_sample_id(stem: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    if not cleaned:
        cleaned = "sample"
    if cleaned[0] in "._-":
        cleaned = "s" + cleaned
    return cleaned[:SAMPLE_ID_MAX_LENGTH]


def sample_id_valid(value: str) -> bool:
    return _contract_sample_id_valid(value or "")


def infer_pairs(filenames: list[str]) -> PairingResult:
    """Group FASTQ filenames into PE pairs; multi-lane stays separate rows."""
    buckets: dict[str, dict[str, list[str]]] = {}
    unpaired: list[str] = []
    seen: set[str] = set()

    for raw in filenames:
        name = (raw or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        stem = strip_fastq_extension(name)
        if stem is None:
            unpaired.append(name)
            continue
        classified = classify_mate(stem)
        if classified is None:
            unpaired.append(name)
            continue
        key, mate = classified
        slots = buckets.setdefault(key, {"R1": [], "R2": []})
        slots[mate].append(name)

    pairs: list[PairedFastqFiles] = []
    ambiguous: list[str] = []
    for key, slots in buckets.items():
        r1s = slots["R1"]
        r2s = slots["R2"]
        if len(r1s) == 1 and len(r2s) == 1:
            pairs.append(
                PairedFastqFiles(
                    sample_id=default_sample_id(key),
                    stem=key,
                    r1_name=r1s[0],
                    r2_name=r2s[0],
                )
            )
        elif len(r1s) > 1 or len(r2s) > 1:
            ambiguous.extend(r1s)
            ambiguous.extend(r2s)
        else:
            unpaired.extend(r1s)
            unpaired.extend(r2s)

    pairs.sort(key=lambda item: (item.sample_id.lower(), item.r1_name.lower()))
    return PairingResult(
        pairs=tuple(pairs),
        unpaired=tuple(sorted(set(unpaired), key=str.lower)),
        ambiguous=tuple(sorted(set(ambiguous), key=str.lower)),
    )


def is_fastq_filename(name: str) -> bool:
    lowered = (name or "").lower()
    return any(lowered.endswith(suffix) for suffix in FASTQ_SUFFIXES)
