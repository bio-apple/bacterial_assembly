"""Copy legacy SQLite business data into PostgreSQL (ADR 0015 / 0029).

The SQLite file is backed up (``<db dir>/backups/jobs.sqlite3.<UTC stamp>``) before
anything is read, and is never modified or deleted. The migration is idempotent
(``ON CONFLICT DO NOTHING``) and verifies row counts after copying.

Tables: samples, sequencing_batches, uploads, jobs, job_steps, notices.
``job_steps`` ids are deterministic UUIDv5 values derived from (job_id, step_name),
``step_type`` is derived from the step name, and stale non-terminal steps of
finished jobs are reconciled the same way ``web.step_read_model.step_status`` does at read time.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from web.migrate_pg import apply_migrations
from web.pg import connection


def _ts(value):
    if value in (None, ""):
        return None
    return value


TERMINAL_JOB_STATUSES = frozenset({"succeeded", "partial_success", "failed", "cancelled"})
STEP_NAMESPACE = uuid.UUID("6f1c1d0e-5a52-4d54-9b0e-7a2b1d6c9a10")


# Columns older SQLite files may lack (the Web app used to ALTER them in at startup).
OPTIONAL_JOB_COLUMNS = (
    "module_id", "cancel_requested", "cancel_requested_at", "rerun_of", "sample_id",
    "sequencing_batch_id", "attempt", "heartbeat_at", "worker_id", "archived_at",
    "spades_kmers", "archive_path", "error", "started_at", "completed_at", "updated_at",
)


def step_type_for(step_name: str) -> str:
    """Heuristic step_type for legacy SQLite step names (fastp/quast/summary/assembly)."""
    name = (step_name or "").strip().lower()
    if name == "validatefastq":
        return "validatefastq"
    if name == "fastp":
        return "fastp"
    if "quast" in name:
        return "quast"
    if name in {"summary", "comparison"}:
        return "summary"
    return "assembly"


def step_software_for(step_name: str, step_type: str) -> str | None:
    if step_type == "assembly":
        return step_name
    if step_type == "validatefastq":
        return "ValidateFastq"
    if step_type == "fastp":
        return "fastp"
    if step_type == "quast":
        parts = step_name.split(":")
        if parts[0] == "quast" and len(parts) > 1:
            return parts[1]
        return parts[0]
    return step_name


def legacy_step_id(job_id: str, step_name: str) -> str:
    return str(uuid.uuid5(STEP_NAMESPACE, "{}/{}".format(job_id, step_name)))


def map_step_status(status: str | None, job_status: str | None) -> str:
    """Map a legacy step status to the PostgreSQL vocabulary (pending included)."""
    status = (status or "pending").strip().lower()
    if status not in {
        "pending", "queued", "running", "succeeded", "failed", "cancelled", "skipped",
    }:
        status = "pending"
    if job_status in TERMINAL_JOB_STATUSES and status in {"pending", "queued", "running"}:
        if job_status == "cancelled":
            return "cancelled"
        if status == "running":
            return "failed"
        return "skipped"
    return status


def migrate(sqlite_path: Path, *, backup_dir: Path | None = None) -> dict:
    if not sqlite_path.is_file():
        raise RuntimeError("SQLite database not found: {}".format(sqlite_path))
    if backup_dir is None:
        backup_dir = sqlite_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = backup_dir / "jobs.sqlite3.{}".format(stamp)
    shutil.copy2(sqlite_path, backup)

    apply_migrations()
    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row
    counts = {}
    skipped = {"job_steps": 0, "notices_job_unlinked": 0}
    job_status_by_id = {
        row["id"]: row["status"] for row in src.execute("SELECT id, status FROM jobs")
    }
    try:
        with connection() as conn:
            with conn.cursor() as cur:
                present = {
                    row[0]
                    for row in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
                }
                tables = [
                    name
                    for name in (
                        "samples", "sequencing_batches", "uploads", "jobs", "job_steps", "notices",
                    )
                    if name in present
                ]
                for table in tables:
                    rows = src.execute("SELECT * FROM {}".format(table)).fetchall()
                    counts[table] = len(rows)
                    for row in rows:
                        data = dict(row)
                        if table == "jobs":
                            for column in OPTIONAL_JOB_COLUMNS:
                                data.setdefault(column, None)
                            cur.execute(
                                """
                                INSERT INTO jobs (
                                    id, owner, module_id, status, assemblers, threads, sample,
                                    spades_kmers, spades_careful, input_r1, input_r2,
                                    output_dir, archive_path, log_path, error,
                                    cancel_requested, cancel_requested_at, rerun_of,
                                    sample_id, sequencing_batch_id,
                                    created_at, updated_at, started_at, completed_at,
                                    attempt, heartbeat_at, worker_id, archived_at
                                ) VALUES (
                                    %(id)s, %(owner)s, %(module_id)s, %(status)s, %(assemblers)s,
                                    %(threads)s, %(sample)s, %(spades_kmers)s, %(spades_careful)s,
                                    %(input_r1)s, %(input_r2)s, %(output_dir)s, %(archive_path)s,
                                    %(log_path)s, %(error)s, %(cancel_requested)s,
                                    %(cancel_requested_at)s, %(rerun_of)s, %(sample_id)s,
                                    %(sequencing_batch_id)s, %(created_at)s, %(updated_at)s,
                                    %(started_at)s, %(completed_at)s, %(attempt)s,
                                    %(heartbeat_at)s, %(worker_id)s, %(archived_at)s
                                )
                                ON CONFLICT (id) DO NOTHING
                                """,
                                {
                                    **data,
                                    "module_id": data.get("module_id") or "genome-assembly",
                                    "spades_careful": bool(data.get("spades_careful")),
                                    "cancel_requested": bool(data.get("cancel_requested")),
                                    "cancel_requested_at": _ts(data.get("cancel_requested_at")),
                                    "created_at": _ts(data.get("created_at")),
                                    "updated_at": _ts(data.get("updated_at")),
                                    "started_at": _ts(data.get("started_at")),
                                    "completed_at": _ts(data.get("completed_at")),
                                    "heartbeat_at": _ts(data.get("heartbeat_at")),
                                    "archived_at": _ts(data.get("archived_at")),
                                    "attempt": data.get("attempt") or 0,
                                },
                            )
                        elif table == "samples":
                            cur.execute(
                                """
                                INSERT INTO samples (id, owner, name, created_at)
                                VALUES (%(id)s, %(owner)s, %(name)s, %(created_at)s)
                                ON CONFLICT (id) DO NOTHING
                                """,
                                {**data, "created_at": _ts(data.get("created_at"))},
                            )
                        elif table == "sequencing_batches":
                            cur.execute(
                                """
                                INSERT INTO sequencing_batches (
                                    id, owner, sample_id, r1_filename, r2_filename,
                                    r1_sha256, r2_sha256, created_at
                                ) VALUES (
                                    %(id)s, %(owner)s, %(sample_id)s, %(r1_filename)s,
                                    %(r2_filename)s, %(r1_sha256)s, %(r2_sha256)s, %(created_at)s
                                )
                                ON CONFLICT (id) DO NOTHING
                                """,
                                {**data, "created_at": _ts(data.get("created_at"))},
                            )
                        elif table == "uploads":
                            cur.execute(
                                """
                                INSERT INTO uploads (
                                    id, owner, role, filename, size, chunk_size, chunk_count,
                                    sha256, status, assembled_path, created_at, updated_at
                                ) VALUES (
                                    %(id)s, %(owner)s, %(role)s, %(filename)s, %(size)s,
                                    %(chunk_size)s, %(chunk_count)s, %(sha256)s, %(status)s,
                                    %(assembled_path)s, %(created_at)s, %(updated_at)s
                                )
                                ON CONFLICT (id) DO NOTHING
                                """,
                                {
                                    **data,
                                    "created_at": _ts(data.get("created_at")),
                                    "updated_at": _ts(data.get("updated_at")),
                                },
                            )
                        elif table == "job_steps":
                            job_id = data["job_id"]
                            if job_id not in job_status_by_id:
                                skipped["job_steps"] += 1
                                continue
                            step_type = step_type_for(data["step_name"])
                            cur.execute(
                                """
                                INSERT INTO job_steps (
                                    id, job_id, step_name, step_type, software, status,
                                    worker_type, exit_code, error, started_at, completed_at
                                ) VALUES (
                                    %(id)s, %(job_id)s, %(step_name)s, %(step_type)s,
                                    %(software)s, %(status)s, %(worker_type)s, %(exit_code)s,
                                    %(error)s, %(started_at)s, %(completed_at)s
                                )
                                ON CONFLICT (job_id, step_name) DO NOTHING
                                """,
                                {
                                    "id": legacy_step_id(job_id, data["step_name"]),
                                    "job_id": job_id,
                                    "step_name": data["step_name"],
                                    "step_type": step_type,
                                    "software": step_software_for(data["step_name"], step_type),
                                    "status": map_step_status(
                                        data.get("status"), job_status_by_id[job_id]
                                    ),
                                    "worker_type": "assembly" if step_type == "assembly" else "qc",
                                    "exit_code": data.get("exit_code"),
                                    "error": data.get("error"),
                                    "started_at": _ts(data.get("started_at")),
                                    "completed_at": _ts(data.get("completed_at")),
                                },
                            )
                        elif table == "notices":
                            job_id = data.get("job_id")
                            if job_id and job_id not in job_status_by_id:
                                job_id = None
                                skipped["notices_job_unlinked"] += 1
                            cur.execute(
                                """
                                INSERT INTO notices (id, owner, job_id, kind, message, created_at, read_at)
                                VALUES (%(id)s, %(owner)s, %(job_id)s, %(kind)s, %(message)s,
                                        %(created_at)s, %(read_at)s)
                                ON CONFLICT (id) DO NOTHING
                                """,
                                {
                                    **data,
                                    "job_id": job_id,
                                    "created_at": _ts(data.get("created_at")),
                                    "read_at": _ts(data.get("read_at")),
                                },
                            )
                # Keep the BIGSERIAL in step with ids copied from SQLite.
                cur.execute(
                    "SELECT setval(pg_get_serial_sequence('notices', 'id'), "
                    "GREATEST((SELECT COALESCE(MAX(id), 1) FROM notices), 1))"
                )
                verification = {}
                for table in counts:
                    cur.execute("SELECT COUNT(*) AS total FROM {}".format(table))
                    verification[table] = cur.fetchone()["total"]
                # PostgreSQL totals may include rows that already existed; never fewer.
                expected = {
                    name: counts[name] - skipped.get(name, 0) for name in verification
                }
                short = [name for name, total in verification.items() if total < expected[name]]
                if short:
                    # Raised inside the transaction: nothing is committed.
                    raise RuntimeError(
                        "Row-count verification failed for: {}".format(
                            ", ".join(
                                "{} (expected>={}, postgres={})".format(
                                    name, expected[name], verification[name]
                                )
                                for name in short
                            )
                        )
                    )
    finally:
        src.close()
    counts["backup"] = str(backup)
    counts["skipped"] = skipped
    counts["postgres_totals"] = verification
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate SQLite metadata to PostgreSQL")
    parser.add_argument(
        "--sqlite",
        type=Path,
        default=None,
        help="Path to jobs.sqlite3",
    )
    args = parser.parse_args(argv)
    sqlite_path = args.sqlite
    if sqlite_path is None:
        root = Path(__file__).resolve().parents[1]
        data = Path(__import__("os").environ.get("ASSEMBLY_DATA_ROOT", root / "deploy" / "data"))
        sqlite_path = data / "database" / "jobs.sqlite3"
    try:
        counts = migrate(sqlite_path)
    except Exception as error:  # noqa: BLE001
        print("Migration failed: {}".format(error), file=sys.stderr)
        return 1
    print(json.dumps(counts, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
