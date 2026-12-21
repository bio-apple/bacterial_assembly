"""Owner-scoped lab notices.

A disk notice is recorded only from a real event: shutil.disk_usage on
ASSEMBLY_DATA_ROOT / DATA_ROOT reports less than LOW_DISK_FREE_BYTES (5 GiB)
free, or a write raises OSError with errno ENOSPC. Nothing invents one on a timer.
"""

import errno
import shutil
from pathlib import Path
from typing import Any

from web.infra.pg import execute

LOW_DISK_FREE_BYTES = 5 * 1024 ** 3

JOB_VERBS = {
    "submitted": "已提交",
    "running": "开始运行",
    "failed": "执行失败",
    "succeeded": "成功完成",
    "partial_success": "部分完成",
    "cancelled": "已取消",
    "cancelling": "正在取消",
    "resumed": "服务重启后已继续分析",
}


def add_notice(db: Any, owner: str, kind: str, message: str, job_id: str | None = None) -> None:
    if not owner or not message:
        return
    execute(
        db,
        "INSERT INTO notices (owner, job_id, kind, message) VALUES (%s, %s, %s, %s)",
        (owner, job_id, kind, message),
    )


def note_job(db: Any, owner: str, sample: str, job_id: str, kind: str) -> None:
    verb = JOB_VERBS.get(kind)
    if verb is None:
        return
    add_notice(db, owner, kind, "{} {}".format(sample or "样本", verb), job_id)


def note_disk(db: Any, owner: str, sample: str | None = None, job_id: str | None = None) -> None:
    message = "{} 存储空间不足".format(sample) if sample else "存储空间不足"
    add_notice(db, owner, "disk", message, job_id)


def volume_is_low(data_root: Path) -> bool:
    """True when the data volume is under 5 GiB free, or disk_usage itself raises ENOSPC."""
    try:
        usage = shutil.disk_usage(data_root)
    except OSError as error:
        if error.errno == errno.ENOSPC:
            return True
        raise
    return usage.free < LOW_DISK_FREE_BYTES


NOTICE_LIST_LIMIT = 40
DEFAULT_RESUMED_LIMIT = 20


def list_owner_notices(db: Any, owner: str, *, limit: int = NOTICE_LIST_LIMIT) -> list:
    return execute(
        db,
        "SELECT id, job_id, kind, message, created_at, read_at FROM notices "
        "WHERE owner = %s ORDER BY id DESC LIMIT %s",
        (owner, limit),
    ).fetchall()


def unread_count(db: Any, owner: str) -> int:
    return execute(
        db,
        "SELECT COUNT(*) AS unread FROM notices WHERE owner = %s AND read_at IS NULL",
        (owner,),
    ).fetchone()["unread"]


def mark_owner_notices_read(db: Any, owner: str) -> None:
    execute(
        db,
        "UPDATE notices SET read_at = NOW() "
        "WHERE owner = %s AND read_at IS NULL",
        (owner,),
    )


def list_recent_resumed(db: Any, *, limit: int = DEFAULT_RESUMED_LIMIT) -> list:
    limit = max(1, min(int(limit), 100))
    return execute(
        db,
        """
        SELECT n.id AS notice_id, n.job_id, n.message, n.created_at,
               n.owner AS username, j.sample, j.status AS job_status, j.owner
        FROM notices n
        LEFT JOIN jobs j ON j.id = n.job_id
        WHERE n.kind = 'resumed'
        ORDER BY n.id DESC
        LIMIT %s
        """,
        (limit,),
    ).fetchall()


def latest_resumed_for_job(db: Any, job_id: str):
    return execute(
        db,
        """
        SELECT id, message, created_at
        FROM notices
        WHERE job_id = %s AND kind = 'resumed'
        ORDER BY id DESC
        LIMIT 1
        """,
        (job_id,),
    ).fetchone()
