"""Wire tool-runtime cancel/container hooks used by workers and web."""

from __future__ import annotations


def wire_tool_runtime_hooks() -> None:
    """Attach cancel and container adapters to the process tool executor."""
    from scripts.docker_executor import set_cancel_poll, set_container_recorder
    from web.tasks.step_store import set_container
    from web.tasks.task_cancel import job_is_cancelling

    set_cancel_poll(job_is_cancelling)
    set_container_recorder(set_container)
