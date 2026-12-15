"""Validate 应用运行时 environment at process start."""

from __future__ import annotations

import os


class RuntimeConfigError(RuntimeError):
    pass


def task_backend() -> str:
    value = (os.environ.get("TASK_BACKEND") or "postgres_rq").strip() or "postgres_rq"
    if value != "postgres_rq":
        raise RuntimeConfigError(
            "TASK_BACKEND must be postgres_rq (got {!r})".format(value)
        )
    return value


def _require_database_and_redis() -> None:
    task_backend()
    if not os.environ.get("DATABASE_URL", "").strip():
        raise RuntimeConfigError("DATABASE_URL is required (PostgreSQL is the only business database)")
    if not os.environ.get("REDIS_URL", "").strip():
        raise RuntimeConfigError("REDIS_URL is required (RQ task queue)")


def tool_runtime_value() -> str:
    value = os.environ.get("TOOL_RUNTIME", "docker").strip().lower()
    if value in {"", "docker"}:
        return "docker"
    raise RuntimeConfigError("TOOL_RUNTIME must be 'docker', got {!r}".format(value))


def validate_worker_runtime(*, check_docker: bool = True) -> None:
    """Fail fast for RQ worker processes."""
    _require_database_and_redis()
    tool_runtime_value()
    if check_docker:
        _ping_docker()


def validate_web_runtime(*, check_docker: bool = False) -> None:
    """Fail fast for Flask/Gunicorn (secret always; Docker optional until cancel)."""
    secret = os.environ.get("ASSEMBLY_WEB_SECRET", "").strip()
    _require_database_and_redis()
    tool_runtime_value()
    if check_docker:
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
