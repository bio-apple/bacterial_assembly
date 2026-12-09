"""Shared catalog insert and enqueue for new analysis and rerun tasks."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from web.modules import GENOME_ASSEMBLY_MODULE_ID
from web.notices import note_job
from web.pg import execute
from web.task_acceptance import (
    MSG_ADMISSION_DEFERRED,
    MSG_DELIVERY_PENDING,
    AnalysisAcceptResult,
    accept_result_for_existing,
    build_accept_result,
)

# Public intake interface: create / rerun (+ error). Helpers stay module-private
# for tests and internal use; HTTP adapters should not reach past this surface.
__all__ = [
    "AnalysisIntakeError",
    "commit_rerun_analysis",
    "create_analysis_task",
    "create_analysis_task_from_form",
    "enqueue_analysis_task",
]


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
    from web import task_scheduler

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
    from web.job_plan import attach_job_plan
    from web import task_lifecycle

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
    from web.job_serialize import column_value
    from web import task_scheduler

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
    from web.job_plan import attach_job_plan
    from web import task_lifecycle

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


def enqueue_analysis_task(*, job_id: str) -> AnalysisAcceptResult:
    """Ask the global FIFO scheduler to admit a prepared analysis task.

    Catalog is already committed. Redis/RQ delivery failure compensates in
    PostgreSQL and still returns 任务受理 success (delivery=pending).
    Outcome fields come from ``task_acceptance.build_accept_result``.
    """
    from web import task_scheduler

    try:
        task_scheduler.start_job(job_id)
    except Exception:
        # ADR-0005: leave job recoverable in PostgreSQL; do not mark failed.
        task_scheduler.compensate_failed_enqueue(job_id)
    return build_accept_result(job_id)


class AnalysisIntakeError(Exception):
    """Domain failure during 分析任务创建; HTTP adapters map ``code`` / ``status``."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def parse_assembler_order(
    selected: Sequence[str],
    order_raw: str,
    *,
    allowed: Sequence[str],
) -> list[str]:
    from web.errors import parameter_message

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
    from web.errors import parameter_message

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", sample):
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
    from web.errors import PARAMETER_KMER, parameter_message

    kmers_text = (kmers_text or "").strip()
    if kmers_text and "spades" not in assembler_list:
        raise AnalysisIntakeError(
            "parameter_invalid",
            parameter_message("使用 SPAdes 参数时必须选择 SPAdes。"),
        )
    if kmers_text:
        from scripts.run_spades import kmer_list

        try:
            kmer_list(kmers_text)
        except ValueError:
            raise AnalysisIntakeError("parameter_invalid", PARAMETER_KMER) from None
    if careful and "spades" not in assembler_list:
        raise AnalysisIntakeError(
            "parameter_invalid",
            parameter_message("使用 SPAdes 参数时必须选择 SPAdes。"),
        )
    return kmers_text, bool(careful)


def prepare_job_directories(jobs_root: Path, job_id: str) -> dict[str, Path]:
    job_dir = jobs_root / job_id
    input_dir = job_dir / "input"
    work_dir = job_dir / "work"
    output_dir = job_dir / "output"
    logs_dir = job_dir / "logs"
    return {
        "job_dir": job_dir,
        "input_dir": input_dir,
        "work_dir": work_dir,
        "output_dir": output_dir,
        "logs_dir": logs_dir,
        "log_path": logs_dir / "job.log",
    }


def finalize_pair_logs(pair_log: Path, logs_dir: Path) -> None:
    from web.storage_paths import relocate_file

    for name in ("fastq_pair.log", "fastq_pair.json"):
        source = pair_log / name
        if source.is_file():
            relocate_file(source, logs_dir / name)


def create_analysis_task_from_form(
    *,
    connection,
    owner: str,
    form: Mapping,
    claimed: Sequence[Mapping] | None,
    upload_files: tuple[Any, Any] | None,
    config: Mapping,
    allowed_assemblers: Sequence[str],
    threads: int,
    idempotency_key: str | None = None,
) -> AnalysisAcceptResult:
    """Parse submission fields then create; HTTP routes should call only this / rerun."""
    from web.sample_profile import parse_batch_note, parse_sample_profile

    if hasattr(form, "getlist"):
        selected = form.getlist("assembler")
    else:
        raw = form.get("assembler", [])
        selected = list(raw) if isinstance(raw, (list, tuple)) else [raw]
    assembler_list = parse_assembler_order(
        selected,
        form.get("assembler_order", "[]") or "[]",
        allowed=allowed_assemblers,
    )
    sample = parse_sample_name(form.get("sample", "sample") or "sample")
    sample_profile = parse_sample_profile(form)
    batch_note = parse_batch_note(form)
    kmers_text, spades_careful = parse_spades_options(
        assembler_list,
        form.get("spades_kmers", "") or "",
        bool(form.get("spades_careful")),
    )
    return create_analysis_task(
        connection=connection,
        owner=owner,
        sample=sample,
        assembler_list=assembler_list,
        threads=threads,
        kmers_text=kmers_text,
        spades_careful=spades_careful,
        sample_profile=sample_profile,
        batch_label=batch_note["batch_label"],
        platform=batch_note["platform"],
        claimed=claimed,
        upload_files=upload_files,
        config=config,
        idempotency_key=idempotency_key,
    )


def create_analysis_task(
    *,
    connection,
    owner: str,
    sample: str,
    assembler_list: list[str],
    threads: int,
    kmers_text: str,
    spades_careful: bool,
    sample_profile: Mapping | None,
    batch_label: str | None,
    platform: str | None,
    claimed: Sequence[Mapping] | None,
    upload_files: tuple[Any, Any] | None,
    config: Mapping,
    idempotency_key: str | None = None,
) -> AnalysisAcceptResult:
    """Dirs, stage reads, require analyzable reads, catalog, enqueue. Returns accept result."""
    from web.errors import FASTQ_INVALID
    from web.ingest import require_analyzable_reads
    from web.modules import GENOME_ASSEMBLY_MODULE_ID
    from web.storage_paths import contained_path, relocate_file
    from web.upload_io import fastq_extension, session_directory, valid_fastq_filename
    from werkzeug.utils import secure_filename
    from web import task_lifecycle

    try:
        idem_key = task_lifecycle.validate_idempotency_key(idempotency_key)
    except task_lifecycle.LifecycleError as error:
        raise AnalysisIntakeError("parameter_invalid", str(error), 400) from error
    if idem_key:
        with connection() as db:
            with db.cursor() as cur:
                existing = task_lifecycle.find_fresh_idempotent_job(
                    cur, owner=owner, idempotency_key=idem_key
                )
                if existing is not None:
                    return accept_result_for_existing(existing)

    if claimed:
        read_names = tuple(
            "R{}".format(index) + fastq_extension(upload["filename"])
            for index, upload in enumerate(claimed, start=1)
        )
        original_names = (claimed[0]["filename"], claimed[1]["filename"])
        original_sha = (
            checksum_or_none(claimed[0]["sha256"]),
            checksum_or_none(claimed[1]["sha256"]),
        )
    else:
        if not upload_files or len(upload_files) != 2:
            raise AnalysisIntakeError("fastq_invalid", FASTQ_INVALID)
        r1, r2 = upload_files
        if (
            not r1
            or not r2
            or not valid_fastq_filename(r1.filename)
            or not valid_fastq_filename(r2.filename)
        ):
            raise AnalysisIntakeError("fastq_invalid", FASTQ_INVALID)
        read_names = (
            "R1" + fastq_extension(r1.filename),
            "R2" + fastq_extension(r2.filename),
        )
        original_names = (secure_filename(r1.filename), secure_filename(r2.filename))
        original_sha = (None, None)

    job_id = str(uuid.uuid4())
    incoming_dir = Path(config["UPLOAD_INCOMING"]) / job_id
    validated_dir = Path(config["UPLOAD_VALIDATED"]) / job_id
    dirs = prepare_job_directories(Path(config["JOBS_ROOT"]), job_id)
    incoming_paths = [incoming_dir / name for name in read_names]
    validated_paths = [validated_dir / name for name in read_names]
    input_paths = [dirs["input_dir"] / name for name in read_names]
    log_path = dirs["log_path"]
    stored_files = [*incoming_paths, *validated_paths, *input_paths, log_path]
    stored_dirs = [
        dirs["logs_dir"],
        dirs["output_dir"],
        dirs["work_dir"],
        dirs["input_dir"],
        dirs["job_dir"],
        validated_dir,
        incoming_dir,
    ]
    restored: list[tuple[Path, Path]] = []

    def restore_staged_reads():
        for destination, source in reversed(restored):
            if destination.is_file():
                relocate_file(destination, source)

    try:
        if claimed:
            for directory in (
                dirs["input_dir"],
                dirs["work_dir"],
                dirs["output_dir"],
                dirs["logs_dir"],
            ):
                directory.mkdir(parents=True)
            for upload, destination in zip(claimed, input_paths):
                source = contained_path(
                    Path(config["UPLOAD_VALIDATED"]), upload["assembled_path"]
                )
                if not source.is_file() or not source.stat().st_size:
                    raise ValueError("上传尚未完成或校验未通过，不能开始分析。")
                relocate_file(source, destination)
                restored.append((destination, source))
        else:
            r1, r2 = upload_files  # type: ignore[misc]
            incoming_dir.mkdir(parents=True)
            r1.save(incoming_paths[0])
            r2.save(incoming_paths[1])
            if (
                not incoming_paths[0].is_file()
                or not incoming_paths[1].is_file()
                or not incoming_paths[0].stat().st_size
                or not incoming_paths[1].stat().st_size
            ):
                raise ValueError("FASTQ uploads cannot be empty.")
            validated_dir.mkdir(parents=True)
            for source, destination in zip(incoming_paths, validated_paths):
                relocate_file(source, destination)
            incoming_dir.rmdir()
            for directory in (
                dirs["input_dir"],
                dirs["work_dir"],
                dirs["output_dir"],
                dirs["logs_dir"],
            ):
                directory.mkdir(parents=True)
            for source, destination in zip(validated_paths, input_paths):
                relocate_file(source, destination)
            validated_dir.rmdir()
        pair_log = Path(config["TEMP_ROOT"]) / "fastq-checks" / job_id
        require_analyzable_reads(input_paths[0], input_paths[1], log_dir=pair_log)
        finalize_pair_logs(pair_log, dirs["logs_dir"])
        log_path.write_text(
            "MODULE: {}\nSTATUS: queued\n".format(GENOME_ASSEMBLY_MODULE_ID),
            encoding="utf-8",
        )
        with connection() as db:
            insert_new_job_catalog(
                db,
                owner=owner,
                sample=sample,
                job_id=job_id,
                assembler_list=assembler_list,
                threads=threads,
                kmers_text=kmers_text or None,
                spades_careful=spades_careful,
                input_paths=(input_paths[0], input_paths[1]),
                output_dir=dirs["output_dir"],
                log_path=log_path,
                original_names=original_names,
                original_sha=original_sha,
                claimed=claimed,
                sample_profile=sample_profile,
                batch_label=batch_label,
                platform=platform,
            )
            if idem_key:
                with db.cursor() as cur:
                    task_lifecycle.store_idempotency_key(
                        cur, owner=owner, idempotency_key=idem_key, job_id=job_id
                    )
    except OSError as error:
        restore_staged_reads()
        discard_stored_files(stored_files, stored_dirs)
        raise AnalysisIntakeError(
            "storage_error",
            "Could not save uploaded FASTQ files",
            507,
        ) from error
    except ValueError as error:
        restore_staged_reads()
        discard_stored_files(stored_files, stored_dirs)
        raise AnalysisIntakeError("upload_value", str(error), 400) from error
    except Exception:
        restore_staged_reads()
        discard_stored_files(stored_files, stored_dirs)
        raise

    if claimed:
        for upload in claimed:
            try:
                session_directory(Path(config["STAGING_ROOT"]), upload["id"]).rmdir()
            except OSError:
                pass
    return enqueue_analysis_task(job_id=job_id)


def commit_rerun_analysis(
    *,
    connection,
    source_row: Mapping,
    owner: str,
    threads: int,
    jobs_root: Path,
    temp_root: Path,
) -> AnalysisAcceptResult:
    """Prepare dirs, copy inputs, catalog, enqueue a 重新分析."""
    import shutil

    from web.ingest import require_analyzable_reads
    from web.job_artifacts import copy_job_inputs

    try:
        assemblers = json.loads(source_row["assemblers"])
    except (TypeError, json.JSONDecodeError):
        assemblers = None
    if not isinstance(assemblers, list) or not assemblers:
        raise AnalysisIntakeError(
            "parameter_invalid",
            "原来的参数不完整，不能重新分析。",
            409,
        )

    new_id = str(uuid.uuid4())
    dirs = prepare_job_directories(jobs_root, new_id)
    try:
        for directory in (
            dirs["input_dir"],
            dirs["work_dir"],
            dirs["output_dir"],
            dirs["logs_dir"],
        ):
            directory.mkdir(parents=True)
        input_r1, input_r2 = copy_job_inputs(source_row, dirs["input_dir"])
        pair_log = temp_root / "fastq-checks" / str(uuid.uuid4())
        require_analyzable_reads(input_r1, input_r2, log_dir=pair_log)
        finalize_pair_logs(pair_log, dirs["logs_dir"])
        dirs["log_path"].write_text(
            "MODULE: {}\nSTATUS: queued\nRERUN OF: {}\n".format(
                source_row["module_id"], source_row["id"]
            ),
            encoding="utf-8",
        )
        with connection() as db:
            insert_rerun_job_catalog(
                db,
                owner=owner,
                source_row=source_row,
                new_id=new_id,
                input_r1=input_r1,
                input_r2=input_r2,
                output_dir=dirs["output_dir"],
                log_path=dirs["log_path"],
            )
    except FileNotFoundError as error:
        shutil.rmtree(dirs["job_dir"], ignore_errors=True)
        raise AnalysisIntakeError(
            "not_found",
            "原来的测序文件已经不在，不能重新分析。",
            409,
        ) from error
    except OSError as error:
        shutil.rmtree(dirs["job_dir"], ignore_errors=True)
        raise AnalysisIntakeError(
            "storage_full",
            "新任务没有保存成功，请检查磁盘空间。",
            507,
        ) from error
    except Exception:
        shutil.rmtree(dirs["job_dir"], ignore_errors=True)
        raise

    return enqueue_analysis_task(job_id=new_id)