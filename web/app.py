#!/usr/bin/env python3
"""Flask application factory for the 分析工作台."""

from __future__ import annotations

import os
from pathlib import Path

from flask import Flask

from web.http.auth import register_auth
from web.http.bootstrap import (
    configure_database_and_users,
    configure_proxy,
    configure_runtime,
    configure_storage,
    env_flag,
)
from web.http.errors import register_error_handlers
from web.http.routes import register_blueprints
from web.http.security import register_security
from web.http.template_context import register_template_context
from web.intake.modules import ANALYSIS_MODULES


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
    configure_runtime(test_config)
    configure_database_and_users(app, test_config)
    configure_proxy(app)

    register_security(app)
    register_template_context(app)
    register_auth(app)
    register_blueprints(app)
    register_error_handlers(app)
    return app


app = create_app() if os.environ.get("ASSEMBLY_WEB_AUTOCREATE", "1") == "1" else None
