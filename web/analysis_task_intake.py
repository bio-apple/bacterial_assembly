"""Shared catalog insert and enqueue for new analysis and rerun tasks."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from web.modules import BACTERIAL_ASSEMBLY_MODULE_ID
from web.notices import note_job
from web.pg import execute


def discard_stored_files(files: list[Path], directories: list[Path]) -> None:
    for path in files:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    for directory in directories:
        try:
            directory.rmdir()
        except OSError:
            pass


def checksum_or_none(value) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value):
        return value
    return None


_SAMPLE_PROFILE_COLUMNS = (
    "display_name",
    "species_name",
    "strain_code",
    "sample_type",
    "submitter",
    "collected_on",
    "notes",
)


def apply_sample_profile(db: Any, sample_id: str, profile: Mapping | None) -> None:
    """Fill only the fields present on this submission. Blank values stay as stored."""
    if not profile:
        return
    assignments = ", ".join(
        "{column} = COALESCE(%s, {column})".format(column=column)
        for column in _SAMPLE_PROFILE_COLUMNS
    )
    execute(
        db,
        "UPDATE samples SET {} WHERE id = %s".format(assignments),
        tuple(profile.get(column) for column in _SAMPLE_PROFILE_COLUMNS) + (sample_id,),
    )


def reuse_or_create_sample(
    db: Any, owner: str, name: str, profile: Mapping | None = None
) -> str:
    existing = execute(
        db,
        "SELECT id FROM samples WHERE owner = %s AND name = %s",
        (owner, name),
    ).fetchone()
    if existing:
        apply_sample_profile(db, existing["id"], profile)
        return existing["id"]
    sample_id = str(uuid.uuid4())
    # A concurrent insert hits UNIQUE (owner, name); DO NOTHING keeps the surrounding
    # PostgreSQL transaction usable (an IntegrityError would abort it).
    inserted = execute(
        db,
        "INSERT INTO samples (id, owner, name) VALUES (%s, %s, %s) "
        "ON CONFLICT (owner, name) DO NOTHING",
        (sample_id, owner, name),
    )
    if inserted.rowcount == 1:
        apply_sample_profile(db, sample_id, profile)
        return sample_id
    existing = execute(
        db,
        "SELECT id FROM samples WHERE owner = %s AND name = %s",
        (owner, name),
    ).fetchone()
    if existing is None:
        raise RuntimeError("Could not create or find sample {!r}".format(name))
    sample_id = existing["id"]
    apply_sample_profile(db, sample_id, profile)
    return sample_id


def insert_new_job_catalog(
    db: Any,
    *,
    owner: str,
    sample: str,
    job_id: str,
    assembler_list: list[str],
    threads: int,
    kmers_text: str | None,
    spades_careful: bool,
    input_paths: tuple[Path, Path],
    output_dir: Path,
    log_path: Path,
    original_names: tuple[str, str],
    original_sha: tuple[str | None, str | None],
    claimed: Sequence[Mapping] | None,
    sample_profile: Mapping | None = None,
    batch_label: str | None = None,
    platform: str | None = None,
) -> None:
    sample_id = reuse_or_create_sample(db, owner, sample, sample_profile)
    batch_id = str(uuid.uuid4())
    execute(
        db,
        "INSERT INTO sequencing_batches (id, owner, sample_id, r1_filename, "
        "r2_filename, r1_sha256, r2_sha256, batch_label, platform) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            batch_id,
            owner,
            sample_id,
            original_names[0],
            original_names[1],
            original_sha[0],
            original_sha[1],
            batch_label,
            platform,
        ),
    )
    execute(
        db,
        "INSERT INTO jobs (id, owner, module_id, status, assemblers, threads, "
        "sample, spades_kmers, spades_careful, input_r1, input_r2, "
        "output_dir, log_path, sample_id, sequencing_batch_id) "
        "VALUES (%s, %s, %s, 'queued', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            job_id,
            owner,
            BACTERIAL_ASSEMBLY_MODULE_ID,
            json.dumps(assembler_list),
            threads,
            sample,
            kmers_text or None,
            bool(spades_careful),
            str(input_paths[0]),
            str(input_paths[1]),
            str(output_dir),
            str(log_path),
            sample_id,
            batch_id,
        ),
    )
    if claimed:
        for upload, destination in zip(claimed, input_paths):
            cursor = execute(
                db,
                "UPDATE uploads SET status = 'consumed', assembled_path = %s, "
                "updated_at = NOW() "
                "WHERE id = %s AND owner = %s AND status = 'completed'",
                (str(destination), upload["id"], owner),
            )
            if cursor.rowcount != 1:
                raise ValueError("上传尚未完成或校验未通过，不能开始分析。")
    note_job(db, owner, sample, job_id, "submitted")


def insert_rerun_job_catalog(
    db: Any,
    *,
    owner: str,
    source_row: Mapping,
    new_id: str,
    input_r1: Path,
    input_r2: Path,
    output_dir: Path,
    log_path: Path,
) -> None:
    from web.job_serialize import column_value

    kept_sample_id = column_value(source_row, "sample_id")
    kept_batch_id = column_value(source_row, "sequencing_batch_id")
    execute(
        db,
        "INSERT INTO jobs (id, owner, module_id, status, assemblers, threads, "
        "sample, spades_kmers, spades_careful, input_r1, input_r2, "
        "output_dir, log_path, rerun_of, sample_id, sequencing_batch_id) "
        "VALUES (%s, %s, %s, 'queued', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            new_id,
            owner,
            source_row["module_id"],
            source_row["assemblers"],
            source_row["threads"],
            source_row["sample"],
            source_row["spades_kmers"],
            bool(source_row["spades_careful"]),
            str(input_r1),
            str(input_r2),
            str(output_dir),
            str(log_path),
            source_row["id"],
            kept_sample_id,
            kept_batch_id,
        ),
    )


def enqueue_analysis_task(
    *,
    job_id: str,
    owner: str,
    sample: str,
    assemblers: list[str],
    threads: int,
    spades_kmers: str | None,
    spades_careful: bool,
    input_r1: str,
    input_r2: str,
    output_dir: str,
    log_path: str,
) -> None:
    """Plan steps and enqueue the first work item. The catalog row must already exist."""
    from web.job_submit import compensate_failed_enqueue, enqueue_rq_pipeline

    try:
        enqueue_rq_pipeline(
            job_id=job_id,
            owner=owner,
            sample=sample,
            assemblers=assemblers,
            threads=threads,
            spades_kmers=spades_kmers,
            spades_careful=spades_careful,
            input_r1=input_r1,
            input_r2=input_r2,
            output_dir=output_dir,
            log_path=log_path,
        )
    except Exception:
        compensate_failed_enqueue(job_id)
        raise