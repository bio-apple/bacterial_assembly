"""Start an RQ worker for the assembly or qc queue."""

from __future__ import annotations

import argparse
import sys

import os

from rq import SimpleWorker, Worker

from web.infra.rq_adapter import ASSEMBLY_QUEUE, QC_QUEUE, redis_connection
from web.infra.runtime_config import validate_worker_runtime
from web.tasks.runtime_hooks import wire_tool_runtime_hooks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RQ worker for bacterial assembly")
    parser.add_argument(
        "role",
        choices=("assembly", "qc"),
        help="Worker role / queue to consume",
    )
    parser.add_argument(
        "--burst",
        action="store_true",
        help="Process queued jobs then exit",
    )
    parser.add_argument(
        "--simple",
        action="store_true",
        help="Run jobs in-process (no fork); avoids post-fork DB pool hangs on macOS",
    )
    args = parser.parse_args(argv)
    validate_worker_runtime(check_docker=True)
    wire_tool_runtime_hooks()
    from web.infra.ops_counters import set_process_role

    set_process_role("worker:{}".format(args.role))
    queue_name = ASSEMBLY_QUEUE if args.role == "assembly" else QC_QUEUE
    # Import jobs module so RQ can resolve callables.
    import web.tasks.rq_jobs  # noqa: F401

    use_simple = args.simple or os.environ.get("RQ_SIMPLE_WORKER", "").strip() in {
        "1",
        "true",
        "yes",
    }
    from web.tasks.job_recovery import recover_interrupted_analysis

    recover_interrupted_analysis()
    worker_cls = SimpleWorker if use_simple else Worker
    worker = worker_cls(
        [queue_name],
        connection=redis_connection(),
        name="{}-{}".format(args.role, os_getpid()),
    )
    worker.work(burst=args.burst, logging_level="INFO")
    return 0


def os_getpid() -> int:
    return os.getpid()


if __name__ == "__main__":
    sys.exit(main())
