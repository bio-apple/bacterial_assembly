#!/usr/bin/env python3
import hashlib
import hmac
import os
import re
import secrets
import tempfile
import time
import uuid
from collections.abc import Mapping
from functools import wraps
from pathlib import Path, PurePosixPath

from flask import (
    Flask,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash
from web.errors import (
    FASTQ_CHECK_UNAVAILABLE,
    FASTQ_INVALID,
    FASTQ_RECORDS,
    INTERNAL,
    PARAMETER_KMER,
    PARAMETER_THREADS,
    RESOURCE_START,
    parameter_message,
)
from web.pg import connection as pg_connection, execute as pg_execute
from web.fastq_check import FastqCheckUnavailable, FastqRecordError
from web.http_errors import fail, storage_error, upload_value_error
from web.modules import ANALYSIS_MODULES
from web.ownership import load_owned_upload, owned_job, require_completed_upload
from web.job_serialize import elapsed_seconds, format_duration
from web.storage_paths import contained_path, is_inside
from web.upload_io import (
    assemble_upload,
    fastq_extension,
    received_indexes,
    serialize_upload,
    session_directory,
    valid_fastq_filename,
    validated_fastq_name,
)
PATH_FIELDS = {
    "path",
    "dest",
    "directory",
    "staging_path",
    "output_dir",
    "assembled_path",
    "input_r1",
    "input_r2",
}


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
        # Lab Fixed-Host Profile defaults to plain HTTP (ADR-0003).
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
        from web.runtime_config import validate_web_runtime, wire_tool_runtime_hooks

        validate_web_runtime(check_docker=False)
        wire_tool_runtime_hooks()
    else:
        from web.runtime_config import wire_tool_runtime_hooks

        wire_tool_runtime_hooks()
    configured_users = app.config.get("USERS")
    if not test_config or os.environ.get("DATABASE_URL", "").strip():
        # PostgreSQL is the only business database (ADR 0029): ensure schema at startup.
        from web.migrate_pg import apply_migrations

        try:
            apply_migrations()
        except Exception as error:
            app.logger.exception("PostgreSQL migration failed at startup")
            raise RuntimeError(
                "Cannot initialise PostgreSQL schema; check DATABASE_URL and database "
                "availability ({})".format(type(error).__name__)
            ) from error
        from web.users_store import ensure_platform_admin, resolve_users

        if os.environ.get("DATABASE_URL", "").strip():
            ensure_platform_admin()
        app.config["USERS"] = resolve_users(
            configured=configured_users if isinstance(configured_users, dict) else None,
            users_file=Path(app.config["USERS_FILE"]),
            import_file_if_empty=not bool(test_config),
        )
        if not test_config and os.environ.get("DATABASE_URL", "").strip():
            from web.job_recovery import recover_interrupted_analysis

            try:
                recover_interrupted_analysis()
            except Exception:
                app.logger.exception("Analysis task recovery at startup failed")
    else:
        if not isinstance(configured_users, dict) or not configured_users:
            raise RuntimeError("test_config must provide a non-empty USERS map without DATABASE_URL")
        app.config["USERS"] = configured_users

    if app.config.get("TRUST_PROXY"):
        # Only when a trusted reverse proxy strips/sets X-Forwarded-*.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    @app.before_request
    def bind_request_id():
        from web.api_contract import new_request_id, normalize_request_id

        incoming = normalize_request_id(request.headers.get("X-Request-Id"))
        g.request_id = incoming or new_request_id()

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        request_id = getattr(g, "request_id", None)
        if request_id:
            response.headers["X-Request-Id"] = request_id
        if app.config.get("SESSION_COOKIE_SECURE"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if response.headers.pop("X-Fastp-Report", None) == "1":
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            )
        else:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self'; script-src 'self'; "
                "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
                "base-uri 'self'; form-action 'self'; object-src 'none'"
            )
        response.headers["Cache-Control"] = "no-store"
        if (
            request_id
            and request.path.startswith("/api/")
            and response.mimetype == "application/json"
            and not response.direct_passthrough
        ):
            try:
                payload = response.get_json(silent=True)
            except Exception:
                payload = None
            if isinstance(payload, dict) and (
                not isinstance(payload.get("meta"), dict)
                or "request_id" not in payload["meta"]
            ):
                from web.api_contract import attach_meta

                response.set_data(
                    jsonify(attach_meta(payload, request_id)).get_data()
                )
        return response

    @app.context_processor
    def analysis_module_context():
        from web.job_serialize import JOB_STATUS_LABELS, STEP_STATE_LABELS
        from web.platform_admin import is_platform_admin

        modules = app.config["ANALYSIS_MODULES"]
        active_module_id = next(
            (module["id"] for module in modules if module["endpoint"] == request.endpoint),
            None,
        )
        username = session.get("username")
        return {
            "analysis_modules": modules,
            "active_module_id": active_module_id,
            "is_platform_admin": is_platform_admin(username) if username else False,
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

    connection = pg_connection

    def csrf_token() -> str:
        token = session.get("csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["csrf_token"] = token
        return token

    def require_csrf() -> None:
        supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not hmac.compare_digest(supplied, expected):
            abort(400, description="Invalid CSRF token")

    def session_account_active() -> bool:
        username = session.get("username")
        if not username:
            return False
        if os.environ.get("DATABASE_URL", "").strip():
            from web.users_store import is_user_enabled

            return is_user_enabled(username)
        return username in app.config.get("USERS", {})

    def session_must_change_password() -> bool:
        from web.password_gate import session_must_change

        return session_must_change(session.get("username"))

    def post_login_redirect():
        if session_must_change_password():
            return redirect(url_for("change_password"))
        return redirect(url_for("overview"))

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not session.get("username"):
                if request.path.startswith("/api/"):
                    return fail("authentication_required", "需要登录。", 401)
                return redirect(url_for("login"))
            if not session_account_active():
                session.clear()
                if request.path.startswith("/api/"):
                    return fail("authentication_required", "需要登录。", 401)
                return redirect(url_for("login"))
            from web.password_gate import gate

            decision = gate(
                request.endpoint,
                request.path.startswith("/api/"),
                username=session.get("username"),
            )
            if decision == "api_forbid":
                return fail("must_change_password", "须先修改密码。", 403)
            if decision == "redirect":
                return redirect(url_for("change_password"))
            return view(*args, **kwargs)

        return wrapped

    @app.get("/login")
    def login():
        if session.get("username"):
            if not session_account_active():
                session.clear()
            else:
                return post_login_redirect()
        return render_template("login.html", csrf_token=csrf_token(), error=None)

    @app.post("/login")
    def login_post():
        require_csrf()
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        if os.environ.get("DATABASE_URL", "").strip():
            from web.users_store import verify_credentials

            valid = verify_credentials(username, password)
        else:
            password_hash = app.config["USERS"].get(username)
            valid = False
            if password_hash:
                try:
                    valid = check_password_hash(password_hash, password)
                except ValueError:
                    valid = False
        if not valid:
            time.sleep(0.25)
            return (
                render_template(
                    "login.html",
                    csrf_token=csrf_token(),
                    error="账号或密码不正确。",
                ),
                401,
            )
        session.clear()
        session["username"] = username
        session["csrf_token"] = secrets.token_urlsafe(32)
        session.permanent = True
        return post_login_redirect()

    @app.post("/logout")
    @login_required
    def logout():
        require_csrf()
        session.clear()
        return redirect(url_for("login"))

    def upload_payload(row: Mapping) -> dict:
        try:
            received = received_indexes(app.config["STAGING_ROOT"], row)
        except LookupError:
            received = []
        return serialize_upload(row, received)

    from types import SimpleNamespace
    from web.routes import register_blueprints

    hooks = SimpleNamespace(
        connection=connection,
        login_required=login_required,
        require_csrf=require_csrf,
        fail=fail,
        storage_error=storage_error,
        upload_value_error=upload_value_error,
        csrf_token=csrf_token,
        owned_job=owned_job,
        load_owned_upload=load_owned_upload,
        require_completed_upload=require_completed_upload,
        upload_payload=upload_payload,
        PATH_FIELDS=PATH_FIELDS,
    )
    register_blueprints(app, hooks)

    def notice_href(job_id: str | None) -> str:
        if job_id and "job_page" in app.view_functions:
            return url_for("job_page", job_id=job_id)
        return url_for("job_history")

    @app.get("/api/notices")
    @login_required
    def list_notices():
        owner = session["username"]
        with connection() as db:
            rows = pg_execute(
                db,
                "SELECT id, job_id, kind, message, created_at, read_at FROM notices "
                "WHERE owner = %s ORDER BY id DESC LIMIT 40",
                (owner,),
            ).fetchall()
            unread = pg_execute(
                db,
                "SELECT COUNT(*) AS unread FROM notices WHERE owner = %s AND read_at IS NULL",
                (owner,),
            ).fetchone()["unread"]
        return jsonify(
            unread=unread,
            notices=[
                {
                    "id": row["id"],
                    "job_id": row["job_id"],
                    "kind": row["kind"],
                    "message": row["message"],
                    "created_at": row["created_at"],
                    "read": row["read_at"] is not None,
                    "href": notice_href(row["job_id"]),
                }
                for row in rows
            ],
        )

    @app.post("/api/notices/read")
    @login_required
    def read_notices():
        require_csrf()
        with connection() as db:
            pg_execute(
                db,
                "UPDATE notices SET read_at = NOW() "
                "WHERE owner = %s AND read_at IS NULL",
                (session["username"],),
            )
        return jsonify(ok=True)

    def public_server_error():
        if request.path.startswith("/api/"):
            return fail("internal_error", INTERNAL, 500)
        return render_template("error.html", message=INTERNAL), 500

    @app.errorhandler(413)
    def request_too_large(_error):
        return fail("upload_failed", "文件上传错误。上传超过了服务器允许的大小。", 413)

    @app.errorhandler(HTTPException)
    def http_exception(error: HTTPException):
        if request.path.startswith("/api/"):
            code = {
                400: "parameter_invalid",
                401: "authentication_required",
                403: "authentication_required",
                404: "not_found",
                409: "conflict",
                413: "upload_failed",
                503: "resource_unavailable",
            }.get(error.code or 500, "internal_error")
            message = error.description or error.name or "请求失败。"
            return fail(code, str(message), int(error.code or 500))
        return error

    @app.errorhandler(500)
    def internal_server_error(error):
        original = getattr(error, "original_exception", None)
        app.logger.error("Request failed", exc_info=original or error)
        return public_server_error()

    @app.errorhandler(Exception)
    def unhandled_error(error):
        if isinstance(error, HTTPException):
            return http_exception(error)
        app.logger.exception("Unhandled request error")
        return public_server_error()

    return app


app = create_app() if os.environ.get("ASSEMBLY_WEB_AUTOCREATE", "1") == "1" else None

