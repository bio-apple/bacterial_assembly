"""Clear user accounts and analysis data while preserving the platform admin."""

from __future__ import annotations

import shutil
from pathlib import Path

from web.job_delete import ACTIVE_STATUSES
from web.pg import connection
from web.platform_admin import PLATFORM_ADMIN_USERNAME
from web.storage_paths import is_inside

USER_DATA_DIRECTORIES = (
    "uploads/incoming",
    "uploads/chunks",
    "uploads/validated",
    "jobs",
    "reports",
    "temp",
    "archive",
)


class FactoryResetBlocked(RuntimeError):
    """A running task could not be stopped, so no reset was performed."""


def reset_user_data(data_root: Path) -> None:
    root = Path(data_root).resolve()
    directories = _managed_directories(root)
    _stop_active_jobs()

    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "LOCK TABLE users, jobs, job_steps, notices, uploads, "
                "sequencing_batches, samples IN ACCESS EXCLUSIVE MODE"
            )
            cur.execute(
                "SELECT id, owner FROM jobs WHERE status = ANY(%s)",
                (list(ACTIVE_STATUSES),),
            )
            if cur.fetchone() is not None:
                raise FactoryResetBlocked("检测到仍在运行的任务。")

            cur.execute("DELETE FROM notices")
            cur.execute("DELETE FROM jobs")
            cur.execute("DELETE FROM uploads")
            cur.execute("DELETE FROM sequencing_batches")
            cur.execute("DELETE FROM samples")
            cur.execute(
                "DELETE FROM users WHERE username <> %s",
                (PLATFORM_ADMIN_USERNAME,),
            )
            for directory in directories:
                _clear_directory(directory)

def _managed_directories(root: Path) -> list[Path]:
    directories = []
    for relative in USER_DATA_DIRECTORIES:
        candidate = root / relative
        for ancestor in (candidate, *candidate.parents):
            if ancestor == root:
                break
            if ancestor.is_symlink():
                raise OSError("拒绝清理包含符号链接的用户数据目录。")
        resolved = candidate.resolve(strict=False)
        if resolved == root or not is_inside(root, resolved):
            raise OSError("用户数据目录不在数据根下。")
        if resolved.exists() and not resolved.is_dir():
            raise OSError("用户数据目录不是文件夹。")
        directories.append(resolved)
    return directories


def _stop_active_jobs() -> None:
    from web.cancel import request_cancel

    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, owner FROM jobs WHERE status = ANY(%s)",
                (list(ACTIVE_STATUSES),),
            )
            active = list(cur.fetchall())

    for row in active:
        try:
            outcome = request_cancel(str(row["id"]), owner=row["owner"])
        except Exception as error:
            raise FactoryResetBlocked("分析任务没有全部停止，未执行重置。") from error
        if not outcome.stopped:
            raise FactoryResetBlocked("分析任务没有全部停止，未执行重置。")


def _clear_directory(directory: Path) -> None:
    if not directory.exists():
        return
    directory.mkdir(parents=True, exist_ok=True)
    for child in directory.iterdir():
        if child.is_symlink() or not child.is_dir():
            child.unlink()
        else:
            shutil.rmtree(child)
