"""Execute analysis steps by invoking existing scripts/run_*.py helpers."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from scripts.assembly_outcome import write_outcome
from scripts.common import append_log
from scripts.method_run import finished_method_outcome, run_filtered_assembly, run_scope_evaluations
from scripts.pipeline_core import ASSEMBLERS, ASSEMBLY_CONTIGS, apply_job_runtime_env
from web.infra.job_paths import work_dir_for_job
from web.infra.pg import connection

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"


def _raise_script_failure(completed: subprocess.CompletedProcess, command: list[str]) -> None:
    detail = (completed.stdout or "").strip()
    if detail:
        raise RuntimeError(detail)
    raise subprocess.CalledProcessError(completed.returncode, command)


def _ui_log(job: dict) -> Path:
    """Job monitor ``运行日志`` reads this file via ``/api/jobs/<id>/log``."""
    return Path(job["log_path"])


def _append_step_and_ui(step_log: Path, ui_log: Path, text: str) -> None:
    append_log(step_log, text)
    if ui_log.resolve() != step_log.resolve():
        append_log(ui_log, text)


def _run_script(
    script: str,
    arguments: list[str],
    log_path: Path,
    versions_path: Path,
    thread_count: int,
    job: dict,
    *,
    memory_gib: int | None = None,
    step_name: str | None = None,
    step_id: str | None = None,
) -> None:
    ui_log = _ui_log(job)
    command = [
        sys.executable,
        str(SCRIPTS / script),
        *arguments,
        "--log",
        str(log_path),
        "--versions-file",
        str(versions_path),
    ]
    header = "\n== {} ==\nCOMMAND: {}\n".format(script, " ".join(command))
    _append_step_and_ui(log_path, ui_log, header)
    env = apply_job_runtime_env(
        os.environ.copy(),
        job_id=str(job["id"]),
        thread_count=thread_count,
        memory_gib=memory_gib,
        step_name=step_name or Path(script).stem,
        step_id=step_id,
    )
    completed = subprocess.run(
        command,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if completed.stdout:
        # Child already streamed tool output into ``log_path`` via ``--log``.
        # Mirror the same screen capture into the UI job.log for live polling.
        if ui_log.resolve() != log_path.resolve():
            append_log(ui_log, completed.stdout)
        else:
            append_log(log_path, completed.stdout)
        print(completed.stdout, end="")
    if completed.returncode:
        _raise_script_failure(completed, command)


def load_job(job_id: str) -> dict:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM jobs WHERE id = %s", (job_id,))
            job = cur.fetchone()
    if job is None:
        raise RuntimeError("unknown job {}".format(job_id))
    return job


def _fastq_check_command() -> list[str] | None:
    raw = os.environ.get("FASTQ_CHECK_COMMAND", "").strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return [raw]
    if isinstance(parsed, list):
        return [str(part) for part in parsed]
    return [str(parsed)]


def run_validatefastq_step(job: dict, step: dict) -> None:
    from web.intake.ingest import validate_job_input_validatefastq
    from web.intake.fastq_check import FastqRecordError

    outdir = work_dir_for_job(job)
    (outdir / "logs").mkdir(parents=True, exist_ok=True)
    log_dir = outdir / "logs" / "validatefastq"
    step_log = outdir / "logs" / "validatefastq.log"
    ui_log = _ui_log(job)
    header = "\n== ValidateFastq ==\nR1: {}\nR2: {}\n".format(
        job["input_r1"],
        job["input_r2"],
    )
    _append_step_and_ui(step_log, ui_log, header)
    try:
        validate_job_input_validatefastq(
            Path(job["input_r1"]),
            Path(job["input_r2"]),
            _fastq_check_command(),
            log_dir=log_dir,
        )
    except FastqRecordError as error:
        _append_step_and_ui(step_log, ui_log, "{}\n".format(error))
        raise RuntimeError(str(error)) from error
    _append_step_and_ui(step_log, ui_log, "ValidateFastq accepted R1 and R2.\n")


def run_fastp_step(job: dict, step: dict) -> None:
    outdir = work_dir_for_job(job)
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "logs").mkdir(parents=True, exist_ok=True)
    log_path = outdir / "run.log"
    versions_path = outdir / "versions.txt"
    if not versions_path.exists():
        versions_path.write_text("", encoding="utf-8")
    try:
        _run_script(
            "run_fastp.py",
            [
                "--r1",
                str(job["input_r1"]),
                "--r2",
                str(job["input_r2"]),
                "--outdir",
                str(outdir / "fastp"),
                "--sample",
                job["sample"],
            ],
            log_path,
            versions_path,
            int(job["threads"]),
            job,
            memory_gib=job.get("_memory_gib"),
            step_name="fastp",
            step_id=str(step["id"]),
        )
    except Exception:
        raise


def run_assembly_step(job: dict, step: dict) -> None:
    method = step["software"] or step["step_name"]
    if method not in ASSEMBLERS:
        raise RuntimeError("unknown assembler {}".format(method))
    outdir = work_dir_for_job(job)
    filtered_r1 = outdir / "fastp" / "{}_R1.fastq.gz".format(job["sample"])
    filtered_r2 = outdir / "fastp" / "{}_R2.fastq.gz".format(job["sample"])
    if not filtered_r1.is_file() or not filtered_r2.is_file():
        raise RuntimeError("clean FASTQ missing; fastp must succeed first")
    method_log = outdir / "logs" / "{}.log".format(method)
    method_versions = outdir / "logs" / "{}.versions.txt".format(method)
    root_log = outdir / "run.log"
    def execute(call):
        if call.script == "filter_contigs.py":
            command = [sys.executable, str(SCRIPTS / call.script), *call.arguments]
            completed = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            ui_log = _ui_log(job)
            if completed.stdout:
                _append_step_and_ui(method_log, ui_log, completed.stdout)
            if completed.returncode:
                _raise_script_failure(completed, command)
            return
        _run_script(
            call.script,
            call.arguments,
            method_log,
            method_versions,
            int(job["threads"]),
            job,
            memory_gib=job.get("_memory_gib"),
            step_name=method,
            step_id=str(step["id"]),
        )

    try:
        run_filtered_assembly(
            method,
            outdir,
            filtered_r1,
            filtered_r2,
            kmers=job.get("spades_kmers") or None,
            careful=bool(job.get("spades_careful")),
            execute=execute,
        )
        done = "[{}] Method assembly complete\n".format(method)
        _append_step_and_ui(root_log, _ui_log(job), done)
    except Exception:
        raise


def run_quast_step(job: dict, step: dict) -> None:
    method = (step["software"] or step["step_name"] or "").removeprefix("quast:")
    if method not in ASSEMBLERS:
        name = step["step_name"]
        method = name.split(":", 1)[1] if name.startswith("quast:") else name
    outdir = work_dir_for_job(job)
    method_log = outdir / "logs" / "{}.log".format(method)
    method_versions = outdir / "logs" / "{}.versions.txt".format(method)
    def execute(call):
        _run_script(
            call.script,
            call.arguments,
            method_log,
            method_versions,
            int(job["threads"]),
            job,
            memory_gib=job.get("_memory_gib"),
            step_name=step["step_name"],
            step_id=str(step["id"]),
        )

    def on_failure(item, error):
        _append_step_and_ui(
            method_log,
            _ui_log(job),
            "QUAST {} failed: {}\n".format(item.log_label, error),
        )

    failures = run_scope_evaluations(method, outdir, execute, on_failure=on_failure)
    # Mark this quast work item failed without touching assembly success.
    if failures:
        raise RuntimeError(
            "{} QUAST evaluation(s) failed for {}".format(failures, method)
        )


def run_summary_step(job: dict, step: dict) -> None:
    outdir = work_dir_for_job(job)
    selected = json.loads(job["assemblers"])
    successful = []
    with connection() as conn:
        with conn.cursor() as cur:
            for method in selected:
                cur.execute(
                    """
                    SELECT status FROM job_steps
                    WHERE job_id = %s AND step_name = %s
                    """,
                    (job["id"], method),
                )
                row = cur.fetchone()
                status = row["status"] if row else "failed"
                if status == "succeeded":
                    successful.append(method)
    root_log = outdir / "run.log"
    ui_log = _ui_log(job)
    if successful:
        command = [
            sys.executable,
            str(SCRIPTS / "summarize_quast.py"),
            "--outdir",
            str(outdir),
        ]
        for name in successful:
            command.extend(["--assembler", name])
        completed = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if completed.stdout:
            _append_step_and_ui(root_log, ui_log, completed.stdout)
        if completed.returncode:
            _raise_script_failure(completed, command)
    successful, failed, outcome, exit_code = finished_method_outcome(selected, successful)
    write_outcome(outdir, outcome, selected, successful, failed, exit_code)


# Re-export for callers that imported contig map from this module.
__all__ = [
    "ASSEMBLERS",
    "ASSEMBLY_CONTIGS",
    "load_job",
    "run_assembly_step",
    "run_validatefastq_step",
    "run_fastp_step",
    "run_quast_step",
    "run_summary_step",
    "work_dir_for_job",
]
