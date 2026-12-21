"""上传归属: look up an upload owned by an account and require it to be analyzable."""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from pathlib import Path

from web.infra.pg import connection, execute
from web.infra.storage_paths import contained_path
from web.intake.upload_io import valid_fastq_filename


def load_owned_upload(upload_id: str, owner: str | None = None) -> Mapping | None:
    try:
        canonical = str(uuid.UUID(str(upload_id)))
    except (TypeError, ValueError, AttributeError):
        return None
    username = owner if owner is not None else _session_owner()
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
        root = _validated_root()
    try:
        validated_dir = Path(root) / str(uuid.UUID(str(row["id"])))
        assembled = contained_path(validated_dir, row["assembled_path"] or "")
    except (OSError, ValueError, LookupError) as error:
        raise ValueError("上传尚未完成或校验未通过，不能开始分析。") from error
    if not assembled.is_file() or assembled.stat().st_size != row["size"]:
        raise ValueError("上传尚未完成或校验未通过，不能开始分析。")
    return row


def _session_owner() -> str:
    from flask import session

    return session["username"]


def _validated_root() -> Path:
    from flask import current_app

    return Path(current_app.config["UPLOAD_VALIDATED"])
