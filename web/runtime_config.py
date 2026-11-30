"""Validate 应用运行时 environment at process start (ADR 0020)."""

from __future__ import annotations

import os

from web.task_backend import task_backend as _task_backend


class RuntimeConfigError(RuntimeError):
    pass


def task_backend() -> str:
    try:
        return _task_backend()
    except RuntimeError as error:
        raise RuntimeConfigError(str(error)) from error


def _require_database_and_redis() -> None:
    task_backend()
    if not os.environ.get("DATABASE_URL", "").strip():
        raise RuntimeConfigError("DATABASE_URL is required (PostgreSQL is the only business database)")
    if not os.environ.get("REDIS_URL", "").strip():
        raise RuntimeConfigError("REDIS_URL is required (RQ task queue)")


def tool_runtime_value() -> str:
    value = os.environ.get("TOOL_RUNTIME", "local").strip().lower()
    if value in {"", "local"}:
        return "local"
    if value == "docker":
        return "docker"
    raise RuntimeConfigError(
        "TOOL_RUNTIME must be 'docker' or 'local', got {!r}".format(value)
    )


def validate_worker_runtime(*, check_docker: bool = True) -> None:
    """Fail fast for RQ worker processes."""
    _require_database_and_redis()
    runtime = tool_runtime_value()
    if runtime == "docker" and check_docker:
        _ping_docker()


def validate_web_runtime(*, check_docker: bool = False) -> None:
    """Fail fast for Flask/Gunicorn (secret always; Docker optional until cancel)."""
    secret = os.environ.get("ASSEMBLY_WEB_SECRET", "").strip()
    # create_app also enforces length; keep a light check here for workers sharing module
    _require_database_and_redis()
    runtime = tool_runtime_value()
    if runtime == "docker" and check_docker:
        _ping_docker()
    if secret is not None and secret == "" and os.environ.get("FLASK_ENV") == "production":
        raise RuntimeConfigError("ASSEMBLY_WEB_SECRET is required")


def _ping_docker() -> None:
    try:
        import docker
    except ImportError as error:
        raise RuntimeConfigError("docker package required when TOOL_RUNTIME=docker") from error
    try:
        docker.from_env().ping()
    except Exception as error:
        raise RuntimeConfigError("Docker Engine unreachable (TOOL_RUNTIME=docker)") from error


def wire_tool_runtime_hooks() -> None:
    """Inject CancelPoll / set_container adapters into scripts.docker_executor."""
    try:
        from scripts.docker_executor import set_cancel_poll, set_container_recorder
        from web.step_store import job_cancel_requested, set_container

        set_cancel_poll(job_cancel_requested)
        set_container_recorder(set_container)
    except Exception:
        pass
