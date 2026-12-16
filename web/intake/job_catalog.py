"""PostgreSQL catalog inserts for new analysis and rerun tasks."""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from web.accounts.notices import note_job
from web.infra.pg import execute
from web.intake.modules import GENOME_ASSEMBLY_MODULE_ID
from web.intake.sample_catalog import reuse_or_create_sample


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
    from web.tasks import task_scheduler

    with db.cursor() as cur:
        task_scheduler.acquire_scheduler_lock(cur)
    execute(
        db,
        "INSERT INTO jobs (id, owner, module_id, status, assemblers, threads, "
        "sample, spades_kmers, spades_careful, input_r1, input_r2, "
        "output_dir, log_path, sample_id, sequencing_batch_id, created_at) "
        "VALUES (%s, %s, %s, 'queued', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, statement_timestamp())",
        (
            job_id,
            owner,
            GENOME_ASSEMBLY_MODULE_ID,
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
    from web.tasks.job_plan import attach_job_plan
    from web.tasks import task_lifecycle

    with db.cursor() as cur:
        attach_job_plan(cur, job_id, assembler_list)
        task_lifecycle.record_transition(
            cur,
            subject_type="job",
            subject_id=job_id,
            job_id=job_id,
            from_status=None,
            to_status="queued",
            actor="user:{}".format(owner),
            reason="submitted",
        )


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
    from web.read_models.job_serialize import column_value
    from web.tasks import task_scheduler

    kept_sample_id = column_value(source_row, "sample_id")
    kept_batch_id = column_value(source_row, "sequencing_batch_id")
    with db.cursor() as cur:
        task_scheduler.acquire_scheduler_lock(cur)
    execute(
        db,
        "INSERT INTO jobs (id, owner, module_id, status, assemblers, threads, "
        "sample, spades_kmers, spades_careful, input_r1, input_r2, "
        "output_dir, log_path, rerun_of, sample_id, sequencing_batch_id, created_at) "
        "VALUES (%s, %s, %s, 'queued', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, statement_timestamp())",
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
    assemblers = json.loads(source_row["assemblers"])
    if not isinstance(assemblers, list) or not all(isinstance(item, str) for item in assemblers):
        raise ValueError("analysis task has an invalid assembler plan")
    from web.tasks.job_plan import attach_job_plan
    from web.tasks import task_lifecycle

    with db.cursor() as cur:
        attach_job_plan(cur, new_id, assemblers)
        task_lifecycle.record_transition(
            cur,
            subject_type="job",
            subject_id=new_id,
            job_id=new_id,
            from_status=None,
            to_status="queued",
            actor="user:{}".format(owner),
            reason="rerun",
        )


