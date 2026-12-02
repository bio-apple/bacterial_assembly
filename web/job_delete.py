"""Delete one owned analysis task and the files that belong only to it."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Mapping

from web.pg import connection
from web.storage_paths import contained_path, is_inside

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = ("queued", "running", "cancelling")


def artifact_paths(job: Mapping, data_root: Path) -> list[Path]:
    """Paths under the data root that hold this task's files."""
    root = data_root.resolve()
    job_id = str(job["id"])
    chosen: list[Path] = []

    def add(path: Path) -> None:
        resolved = path.resolve(strict=False)
        if resolved == root or not is_inside(root, resolved):
            return
        if any(resolved == existing or existing in resolved.parents for existing in chosen):
            return
        chosen[:] = [existing for existing in chosen if resolved not in existing.parents]
        chosen.append(resolved)

    output = contained_path(root, job["output_dir"])
    if output.name == "output" and output.parent.name == job_id:
        add(output.parent)
    else:
        add(output)
    archive = job.get("archive_path")
    if archive:
        try:
            add(contained_path(root, archive))
        except ValueError:
            pass
    add(root / "reports" / job_id)
    return chosen


def remove_owned_job(job: Mapping, data_root: Path) -> None:
    """Drop the task row, then its files. Other accounts' tasks are untouched."""
    job_id = str(job["id"])
    owner = job["owner"]
    paths = artifact_paths(job, data_root)
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE jobs SET rerun_of = NULL WHERE rerun_of = %s AND owner = %s",
                (job_id, owner),
            )
            cur.execute(
                "DELETE FROM jobs WHERE id = %s AND owner = %s",
                (job_id, owner),
            )
            if cur.rowcount != 1:
                raise LookupError("job not found")
    for path in paths:
        if not path.exists():
            continue
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        except OSError:
            logger.exception("could not remove %s for deleted job %s", path, job_id)
