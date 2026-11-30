"""任务归属：当前账号可见的任务与可分析上传。"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from pathlib import Path

from flask import abort, current_app, session

from web.pg import connection, execute
from web.storage_paths import contained_path
from web.upload_io import valid_fastq_filename


def owned_job(job_id: str, owner: str | None = None) -> Mapping:
    """Load a job owned by ``owner`` (default: session username) or abort 404."""
    try:
        uuid.UUID(str(job_id))
    except (TypeError, ValueError, AttributeError):
        abort(404)
    username = owner if owner is not None else session["username"]
    with connection() as db:
        row = execute(
            db,
            "SELECT * FROM jobs WHERE id = %s AND owner = %s",
            (job_id, username),
        ).fetchone()
    if row is None:
        abort(404)
    return row


def load_owned_upload(upload_id: str, owner: str | None = None) -> Mapping | None:
    try:
        canonical = str(uuid.UUID(str(upload_id)))
    except (TypeError, ValueError, AttributeError):
        return None
    username = owner if owner is not None else session["username"]
    with connection() as db:
        return execute(
            db,
            "SELECT * FROM uploads WHERE id = %s AND owner = %s",
            (canonical, username),
        ).fetchone()


def require_completed_upload(
    upload_id: str,
    *,
    owner: str | None = None,
    validated_root: Path | None = None,
) -> Mapping:
    """Return a completed, path-valid upload row or raise LookupError/ValueError."""
    row = load_owned_upload(upload_id, owner=owner)
    if row is None:
        raise LookupError("找不到对应的上传。")
    verified = (
        row["status"] == "completed"
        and row["sha256"]
        and re.fullmatch(r"[0-9a-f]{64}", row["sha256"])
        and valid_fastq_filename(row["filename"])
    )
    if not verified:
        raise ValueError("上传尚未完成或校验未通过，不能开始分析。")
    root = validated_root
    if root is None:
        root = current_app.config["UPLOAD_VALIDATED"]
    try:
        validated_dir = Path(root) / str(uuid.UUID(str(row["id"])))
        assembled = contained_path(validated_dir, row["assembled_path"] or "")
    except (OSError, ValueError, LookupError) as error:
        raise ValueError("上传尚未完成或校验未通过，不能开始分析。") from error
    if not assembled.is_file() or assembled.stat().st_size != row["size"]:
        raise ValueError("上传尚未完成或校验未通过，不能开始分析。")
    return row
