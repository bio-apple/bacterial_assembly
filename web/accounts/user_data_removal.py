"""先停再删：仍在进行的分析任务停干净之前，不删除行，也不删除文件。"""

from __future__ import annotations

from web.infra.pg import connection


def stop_active_jobs(*, owner: str | None, blocked: type[Exception], message: str) -> None:
    from web.tasks.task_cancel import CANCELLABLE_STATUSES, request_cancel

    query = "SELECT id, owner FROM jobs WHERE status = ANY(%s)"
    params: tuple = (list(CANCELLABLE_STATUSES),)
    if owner is not None:
        query = "SELECT id, owner FROM jobs WHERE owner = %s AND status = ANY(%s)"
        params = (owner, list(CANCELLABLE_STATUSES))
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            active = list(cur.fetchall())
    for row in active:
        try:
            outcome = request_cancel(str(row["id"]), owner=row["owner"])
        except Exception as error:
            raise blocked(message) from error
        if not outcome.stopped:
            raise blocked(message)
