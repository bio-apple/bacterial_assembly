"""Application bootstrap: storage, runtime hooks, database/users, proxy."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from web.accounts.viewer import default_directory


def env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise RuntimeError(f"{name} must be a boolean value")


def configure_storage(app: Flask) -> None:
    root = Path(app.config["DATA_ROOT"]).resolve()
    app.config["DATA_ROOT"] = root
    root.mkdir(parents=True, exist_ok=True)
    directories = {
        "UPLOAD_INCOMING": root / "uploads" / "incoming",
        "UPLOAD_CHUNKS": root / "uploads" / "chunks",
        "UPLOAD_VALIDATED": root / "uploads" / "validated",
        "JOBS_ROOT": root / "jobs",
        "REPORTS_ROOT": root / "reports",
        "TEMP_ROOT": root / "temp",
        "ARCHIVE_ROOT": root / "archive",
    }
    for key, path in directories.items():
        path.mkdir(parents=True, exist_ok=True)
        app.config[key] = path
    # Chunked uploads already stage bytes under STAGING_ROOT. That path is chunks.
    app.config["STAGING_ROOT"] = app.config["UPLOAD_CHUNKS"]
    temp_root = str(app.config["TEMP_ROOT"])
    os.environ["TMPDIR"] = temp_root
    os.environ["TMP"] = temp_root
    os.environ["TEMP"] = temp_root
    tempfile.tempdir = temp_root


def configure_runtime(test_config: dict | None) -> None:
    from web.tasks.runtime_hooks import wire_tool_runtime_hooks

    if not test_config:
        from web.infra.runtime_config import validate_web_runtime

        validate_web_runtime(check_docker=False)
    wire_tool_runtime_hooks()


def configure_database_and_users(app: Flask, test_config: dict | None) -> None:
    configured_users = app.config.get("USERS")
    if not test_config or os.environ.get("DATABASE_URL", "").strip():
        # PostgreSQL is the only business database: ensure schema at startup.
        from web.migrate_pg import apply_migrations

        try:
            apply_migrations()
        except Exception as error:
            app.logger.exception("PostgreSQL migration failed at startup")
            raise RuntimeError(
                "Cannot initialise PostgreSQL schema; check DATABASE_URL and database "
                "availability ({})".format(type(error).__name__)
            ) from error
        from web.accounts.users_store import ensure_platform_admin, resolve_users

        if os.environ.get("DATABASE_URL", "").strip():
            ensure_platform_admin()
        app.config["USERS"] = resolve_users(
            configured=configured_users if isinstance(configured_users, dict) else None,
            users_file=Path(app.config["USERS_FILE"]),
            import_file_if_empty=not bool(test_config),
        )
        if not test_config and os.environ.get("DATABASE_URL", "").strip():
            from web.tasks.job_recovery import recover_interrupted_analysis

            try:
                recover_interrupted_analysis()
            except Exception:
                app.logger.exception("Analysis task recovery at startup failed")
    else:
        if not isinstance(configured_users, dict) or not configured_users:
            raise RuntimeError("test_config must provide a non-empty USERS map without DATABASE_URL")
        app.config["USERS"] = configured_users
    # 查看者 adapter: chosen once here so no caller branches on DATABASE_URL.
    app.extensions["viewer_directory"] = default_directory(app.config["USERS"])


def configure_proxy(app: Flask) -> None:
    if app.config.get("TRUST_PROXY"):
        # Only when a trusted reverse proxy strips/sets X-Forwarded-*.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
