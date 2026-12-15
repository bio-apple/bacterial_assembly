#!/usr/bin/env python3
"""Flask application factory for the 分析工作台."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from flask import Flask, request, session
from werkzeug.middleware.proxy_fix import ProxyFix

from web.http.auth import register_auth
from web.http.errors import register_error_handlers
from web.http.security import register_security
from web.read_models.job_serialize import JOB_STATUS_LABELS, STEP_STATE_LABELS
from web.intake.modules import ANALYSIS_MODULES
from web.http.routes import register_blueprints
from web.accounts.viewer import current_viewer, default_directory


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


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("ASSEMBLY_WEB_SECRET"),
        USERS_FILE=os.environ.get("ASSEMBLY_USERS_FILE", "/config/users.json"),
        DATA_ROOT=os.environ.get("ASSEMBLY_DATA_ROOT", "/data"),
        PIPELINE_PATH=Path(__file__).resolve().parents[1] / "run_pipeline.py",
        ANALYSIS_MODULES=ANALYSIS_MODULES,
        SESSION_COOKIE_HTTPONLY=True,
        # Lab Fixed-Host Profile defaults to plain HTTP.
        SESSION_COOKIE_SECURE=env_flag("ASSEMBLY_SESSION_COOKIE_SECURE", False),
        SESSION_COOKIE_SAMESITE="Lax",
        TRUST_PROXY=env_flag("ASSEMBLY_TRUST_PROXY", False),
        PERMANENT_SESSION_LIFETIME=8 * 60 * 60,
        MAX_CONTENT_LENGTH=None,
        UPLOAD_CHUNK_SIZE=8 * 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)
    if not isinstance(app.config["SECRET_KEY"], str) or len(app.config["SECRET_KEY"]) < 32:
        raise RuntimeError("Set ASSEMBLY_WEB_SECRET to a random secret of at least 32 characters")
    app.config["UPLOAD_CHUNK_SIZE"] = int(app.config["UPLOAD_CHUNK_SIZE"])
    if app.config["UPLOAD_CHUNK_SIZE"] < 1:
        raise RuntimeError("UPLOAD_CHUNK_SIZE must be a positive integer")
    configure_storage(app)
    if not test_config:
        from web.infra.runtime_config import validate_web_runtime
        from web.tasks.runtime_hooks import wire_tool_runtime_hooks

        validate_web_runtime(check_docker=False)
        wire_tool_runtime_hooks()
    else:
        from web.tasks.runtime_hooks import wire_tool_runtime_hooks

        wire_tool_runtime_hooks()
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

    if app.config.get("TRUST_PROXY"):
        # Only when a trusted reverse proxy strips/sets X-Forwarded-*.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    register_security(app)

    @app.context_processor
    def analysis_module_context():
        modules = app.config["ANALYSIS_MODULES"]
        active_module_id = next(
            (module["id"] for module in modules if module["endpoint"] == request.endpoint),
            None,
        )
        username = session.get("username")
        return {
            "analysis_modules": modules,
            "active_module_id": active_module_id,
            "is_platform_admin": current_viewer().is_admin if username else False,
            "JOB_STATUS_LABELS": JOB_STATUS_LABELS,
            "STEP_STATE_LABELS": STEP_STATE_LABELS,
            "active_page": {
                "overview": "overview",
                "device_info": "device",
                "job_history": "history",
                "module_index": "modules",
                "dashboard": "dashboard",
                "job_page": "monitor",
                "job_report": "monitor",
                "admin_accounts": "admin",
                "change_password": "account",
            }.get(request.endpoint, "modules"),
        }

    register_auth(app)
    register_blueprints(app)
    register_error_handlers(app)
    return app


app = create_app() if os.environ.get("ASSEMBLY_WEB_AUTOCREATE", "1") == "1" else None
