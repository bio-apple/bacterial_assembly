"""Session auth, CSRF, login/logout, and login_required."""

from __future__ import annotations

import hmac
import secrets
import time
from functools import wraps

from flask import (
    Flask,
    abort,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from web.http.errors import fail
from web.accounts.viewer import current_viewer, default_directory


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
    if not session.get("username"):
        return False
    return current_viewer().enabled


def session_must_change_password() -> bool:
    return current_viewer().must_change_password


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
        decision = current_viewer().gate(
            request.endpoint, request.path.startswith("/api/")
        )
        if decision == "api_forbid":
            return fail("must_change_password", "须先修改密码。", 403)
        if decision == "redirect":
            return redirect(url_for("change_password"))
        return view(*args, **kwargs)

    return wrapped


def platform_admin_required(view):
    """Platform-admin gate; missing/non-admin callers get 404 (pages) or JSON 404."""

    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_viewer().is_admin:
            if request.path.startswith("/api/"):
                return fail("not_found", "未找到。", 404)
            abort(404)
        return view(*args, **kwargs)

    return wrapped


def register_auth(app: Flask) -> None:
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
        directory = app.extensions.get("viewer_directory") or default_directory(
            app.config.get("USERS") if isinstance(app.config.get("USERS"), dict) else None
        )
        valid = directory.verify(username, password)
        if not valid:
            time.sleep(0.25)
            return (
                render_template(
                    "login.html",
                    csrf_token=csrf_token(),
                    error="账号或密码不正确。请核对后重试，或联系管理员重置密码。",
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
