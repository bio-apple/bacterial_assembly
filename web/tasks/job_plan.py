"""分析任务步骤计划: attach pending work items under the caller's transaction."""

from __future__ import annotations

from web.tasks.step_store import new_id


def insert_job_steps(cur, job_id: str, assemblers: list[str]) -> list[str]:
    """Insert pending steps for a catalog row using the caller's transaction."""
    step_ids: list[str] = []
    validatefastq_id = new_id()
    cur.execute(
        """
        INSERT INTO job_steps (
            id, job_id, step_name, step_type, software, status, worker_type
        ) VALUES (%s, %s, 'validatefastq', 'validatefastq', 'ValidateFastq', 'pending', 'qc')
        """,
        (validatefastq_id, job_id),
    )
    step_ids.append(validatefastq_id)
    fastp_id = new_id()
    cur.execute(
        """
        INSERT INTO job_steps (
            id, job_id, step_name, step_type, software, status, worker_type
        ) VALUES (%s, %s, 'fastp', 'fastp', 'fastp', 'pending', 'qc')
        """,
        (fastp_id, job_id),
    )
    step_ids.append(fastp_id)
    for method in assemblers:
        sid = new_id()
        cur.execute(
            """
            INSERT INTO job_steps (
                id, job_id, step_name, step_type, software, status, worker_type
            ) VALUES (%s, %s, %s, 'assembly', %s, 'pending', 'assembly')
            """,
            (sid, job_id, method, method),
        )
        step_ids.append(sid)
        qid = new_id()
        cur.execute(
            """
            INSERT INTO job_steps (
                id, job_id, step_name, step_type, software, status, worker_type
            ) VALUES (%s, %s, %s, 'quast', %s, 'pending', 'qc')
            """,
            (qid, job_id, "quast:{}".format(method), method),
        )
        step_ids.append(qid)
    summary_id = new_id()
    cur.execute(
        """
        INSERT INTO job_steps (
            id, job_id, step_name, step_type, software, status, worker_type
        ) VALUES (%s, %s, 'summary', 'summary', 'summary', 'pending', 'qc')
        """,
        (summary_id, job_id),
    )
    step_ids.append(summary_id)
    return step_ids


def attach_job_plan(cur, job_id: str, assemblers: list[str]) -> list[str]:
    """Attach the step plan after the jobs row is written under the queue-order lock."""
    return insert_job_steps(cur, job_id, assemblers)
