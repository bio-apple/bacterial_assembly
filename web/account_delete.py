"""Delete one preconfigured account and the data that belongs to it."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from web.job_delete import ACTIVE_STATUSES, artifact_paths
from web.pg import connection
from web.platform_admin import PLATFORM_ADMIN_USERNAME
from web.storage_paths import contained_path, is_inside
from web.upload_io import session_directory
from web.users_store import fetch_user

logger = logging.getLogger(__name__)


class AccountDeleteBlocked(RuntimeError):
    """An analysis task is still running, so the account was left in place."""


def delete_account(username: str, data_root: Path) -> None:
    """Remove the account after its active tasks have stopped.

    PostgreSQL rows and files under the data root go together. An import file
    such as users.json is left untouched. If any active task cannot be stopped,
    no rows or files are removed.
    """
    if username == PLATFORM_ADMIN_USERNAME:
        raise PermissionError("不能删除平台管理员。")
    if fetch_user(username) is None:
        raise LookupError(username)
    root = data_root.resolve()
    _stop_active_jobs(username)
    jobs, uploads = _owned_rows(username)
    paths = _owned_paths(root, jobs, uploads)
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM jobs WHERE owner = %s", (username,))
            cur.execute("DELETE FROM notices WHERE owner = %s", (username,))
            cur.execute("DELETE FROM uploads WHERE owner = %s", (username,))
            cur.execute("DELETE FROM sequencing_batches WHERE owner = %s", (username,))
            cur.execute("DELETE FROM samples WHERE owner = %s", (username,))
            cur.execute("DELETE FROM users WHERE username = %s", (username,))
            if cur.rowcount != 1:
                raise LookupError(username)
    for path in paths:
        _remove_path(path, root, username)


def _stop_active_jobs(username: str) -> None:
    from web.cancel import request_cancel

    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, status FROM jobs WHERE owner = %s AND status = ANY(%s)",
                (username, list(ACTIVE_STATUSES)),
            )
            active = list(cur.fetchall())
    for row in active:
        try:
            outcome = request_cancel(str(row["id"]), owner=username)
        except Exception as error:
            raise AccountDeleteBlocked("分析容器没有停下来，账号没有删除。") from error
        if not outcome.stopped:
            raise AccountDeleteBlocked("分析容器没有停下来，账号没有删除。")


def _owned_rows(username: str) -> tuple[list[dict], list[dict]]:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM jobs WHERE owner = %s", (username,))
            jobs = [dict(row) for row in cur.fetchall()]
            cur.execute(
                "SELECT id, assembled_path FROM uploads WHERE owner = %s",
                (username,),
            )
            uploads = [dict(row) for row in cur.fetchall()]
    return jobs, uploads


def _owned_paths(root: Path, jobs: list[dict], uploads: list[dict]) -> list[Path]:
    chosen: list[Path] = []

    def add(path: Path) -> None:
        resolved = path.resolve(strict=False)
        if resolved == root or not is_inside(root, resolved):
            return
        if any(resolved == existing or existing in resolved.parents for existing in chosen):
            return
        chosen[:] = [existing for existing in chosen if resolved not in existing.parents]
        chosen.append(resolved)

    for job in jobs:
        for path in artifact_paths(job, root):
            add(path)
        add(root / "temp" / "fastq-checks" / str(job["id"]))
    chunks = root / "uploads" / "chunks"
    validated = root / "uploads" / "validated"
    for upload in uploads:
        upload_id = str(upload["id"])
        for base in (chunks, validated):
            try:
                add(session_directory(base, upload_id))
            except LookupError:
                continue
        assembled = upload.get("assembled_path")
        if assembled:
            try:
                add(contained_path(root, assembled))
            except ValueError:
                pass
        add(root / "temp" / "fastq-checks" / upload_id)
    return chosen


def _remove_path(path: Path, root: Path, username: str) -> None:
    if not path.exists():
        return
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    except OSError:
        logger.exception("could not remove %s for deleted account %s", path, username)
