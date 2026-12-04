"""Shared runtime helpers for CLI and RQ step runners.

Length scopes live in scripts.length_scopes. One method run lives in scripts.method_run.
"""

from __future__ import annotations

from scripts.assembly_outcome import ASSEMBLER_OUTPUTS

ASSEMBLERS = ("spades", "unicycler", "shovill", "megahit")
ASSEMBLY_CONTIGS = ASSEMBLER_OUTPUTS


def apply_job_runtime_env(
    env: dict,
    *,
    job_id: str,
    thread_count: int,
    memory_gib: int | None = None,
    step_name: str | None = None,
    step_id: str | None = None,
) -> dict:
    env["_ASSEMBLY_ASSIGNED_THREADS"] = str(thread_count)
    env["_ASSEMBLY_JOB_ID"] = str(job_id)
    if memory_gib is not None:
        env["_ASSEMBLY_METHOD_MEMORY_GIB"] = str(memory_gib)
    if step_name:
        env["_ASSEMBLY_STEP_NAME"] = step_name
    if step_id:
        env["_ASSEMBLY_STEP_ID"] = step_id
    return env
