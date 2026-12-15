"""Phase 3 smoke: migrate (optional), create noop step, enqueue, optionally burst-run."""

from __future__ import annotations

import argparse
import sys

from web.infra.pg import connection
from web.tasks.work_item_delivery import deliver_step as enqueue_step
from web.tasks.step_store import get_step, new_id


def create_demo_job_with_noop(*, owner: str = "demo") -> tuple[str, str]:
    """Insert a minimal job + noop step for local smoke only."""
    job_id = new_id()
    step_id = new_id()
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO jobs (
                    id, owner, status, assemblers, threads, sample,
                    spades_careful, input_r1, input_r2, output_dir, log_path
                ) VALUES (
                    %s, %s, 'queued', %s, 1, 'demo',
                    FALSE, '/data/demo/r1.fq', '/data/demo/r2.fq',
                    %s, %s
                )
                """,
                (
                    job_id,
                    owner,
                    '["noop"]',
                    "/data/jobs/{}/work".format(job_id),
                    "/data/jobs/{}/logs/job.log".format(job_id),
                ),
            )
            cur.execute(
                """
                INSERT INTO job_steps (
                    id, job_id, step_name, step_type, software, status, worker_type
                ) VALUES (
                    %s, %s, 'noop', 'noop', 'noop', 'pending', 'qc'
                )
                """,
                (step_id, job_id),
            )
    return job_id, step_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Enqueue a noop QC step")
    parser.add_argument(
        "--migrate",
        action="store_true",
        help="Apply PostgreSQL migrations before enqueue",
    )
    parser.add_argument(
        "--run-worker",
        action="store_true",
        help="Run a burst QC worker after enqueue",
    )
    args = parser.parse_args(argv)

    if args.migrate:
        from web.migrate_pg import apply_migrations

        applied = apply_migrations()
        print("migrations:", ",".join(applied) if applied else "none")

    job_id, step_id = create_demo_job_with_noop()
    print("job_id={}".format(job_id))
    print("step_id={}".format(step_id))
    enqueue_step(step_id, "qc")
    print("enqueued qc noop")

    if args.run_worker:
        from web.rq_worker import main as worker_main

        worker_main(["qc", "--burst"])

    with connection() as conn:
        with conn.cursor() as cur:
            step = get_step(cur, step_id)
    print("final_status={}".format(step["status"] if step else "missing"))
    return 0 if step and step["status"] == "succeeded" else (0 if not args.run_worker else 1)


if __name__ == "__main__":
    raise SystemExit(main())
