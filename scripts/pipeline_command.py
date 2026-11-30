"""Command line for running ``run_pipeline.py`` directly (standalone CLI contract)."""

from __future__ import annotations

import sys
import uuid


def build_pipeline_command(
    pipeline,
    job_id: str,
    r1,
    r2,
    outdir,
    sample: str,
    assemblers: list[str],
    spades_kmers: str | None,
    spades_careful: bool,
) -> list[str]:
    command = [
        sys.executable,
        str(pipeline),
        "--r1",
        str(r1),
        "--r2",
        str(r2),
        "--outdir",
        str(outdir),
        "--sample",
        sample,
        "--job-id",
        str(uuid.UUID(str(job_id))),
    ]
    for assembler in assemblers:
        command.extend(["--assembler", assembler])
    if "spades" in assemblers and spades_kmers:
        command.extend(["--spades-kmers", spades_kmers])
    if "spades" in assemblers and spades_careful:
        command.append("--spades-careful")
    return command
