"""查看者: the logged-in account behind the current request.

One module decides what a 查看者 may do: administrator features, which jobs are
visible, whether a job can be re-analysed, and whether 改密门禁 applies. Account
state comes from a ``ViewerDirectory`` adapter chosen once by ``create_app``:
PostgreSQL in production, an in-memory USERS map in unit tests. Callers never
branch on ``DATABASE_URL`` themselves.

A 查看者 is resolved at most once per request (cached on ``flask.g``), so an
account disabled, demoted or forced to change password takes effect on the next
request.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from web.accounts.constants import (
    PLATFORM_ADMIN_INITIAL_PASSWORD,
    PLATFORM_ADMIN_USERNAME,
    ROLE_ADMIN,
    ROLE_LABELS,
    ROLE_USER,
    ROLES,
)

# Statuses the 任务列表 offers a cancel action for (matches the per-row button).
CANCELLABLE_LISTED_STATUSES = frozenset({"queued", "running"})

GateDecision = Literal["allow", "redirect", "api_forbid"]
ALLOWED_ENDPOINTS_WHEN_MUST_CHANGE = frozenset(
    {"change_password", "change_password_post", "logout"}
)


def is_builtin_admin(username: str | None) -> bool:
    """The fixed account named admin; it can never be disabled, deleted or demoted."""
    return username == PLATFORM_ADMIN_USERNAME


@dataclass(frozen=True)
class AccountState:
    """What the directory knows about one account."""

    enabled: bool
    role: str
    must_change_password: bool


class ViewerDirectory(Protocol):
    def lookup(self, username: str) -> AccountState | None: ...

    def verify(self, username: str, password: str) -> bool: ...


class PostgresDirectory:
    """Accounts stored in PostgreSQL (the production adapter)."""

    def lookup(self, username: str) -> AccountState | None:
        from web.accounts.users_store import fetch_user

        row = fetch_user(username)
        if row is None:
            return None
        return AccountState(
            enabled=not bool(row.get("disabled")),
            role=row.get("role") or ROLE_USER,
            must_change_password=bool(row.get("must_change_password")),
        )

    def verify(self, username: str, password: str) -> bool:
        from web.accounts.users_store import verify_credentials

        return verify_credentials(username, password)


class MemoryDirectory:
    """A fixed USERS map (unit tests without a database).

    Only the built-in admin is an administrator and nobody must change password.
    """

    def __init__(self, users: Mapping[str, object]):
        self._users = users

    def lookup(self, username: str) -> AccountState | None:
        if username not in self._users:
            return None
        role = ROLE_ADMIN if is_builtin_admin(username) else ROLE_USER
        return AccountState(enabled=True, role=role, must_change_password=False)

    def verify(self, username: str, password: str) -> bool:
        from werkzeug.security import check_password_hash

        password_hash = self._users.get(username)
        if not password_hash:
            return False
        try:
            return check_password_hash(str(password_hash), password)
        except ValueError:
            return False


def default_directory(users: Mapping[str, object] | None = None) -> ViewerDirectory:
    """Pick the adapter for this process: PostgreSQL when configured, else memory."""
    if os.environ.get("DATABASE_URL", "").strip():
        return PostgresDirectory()
    return MemoryDirectory(users or {})


def _directory() -> ViewerDirectory:
    from flask import current_app, has_app_context

    if has_app_context():
        installed = current_app.extensions.get("viewer_directory")
        if installed is not None:
            return installed
    return default_directory()


@dataclass(frozen=True)
class Viewer:
    username: str
    role: str
    enabled: bool
    must_change_password: bool

    @property
    def is_admin(self) -> bool:
        """Built-in admin always; others only while enabled with role admin."""
        if is_builtin_admin(self.username):
            return True
        return self.enabled and self.role == ROLE_ADMIN

    @property
    def can_use_workbench(self) -> bool:
        return self.enabled

    def job_scope(self, owner_filter: str = "") -> tuple[str, list]:
        """SQL fragment + params constraining ``jobs`` rows this viewer may list.

        Administrators: every job, or ``owner = owner_filter`` when given.
        Everyone else: only their own jobs (``owner_filter`` is ignored).
        """
        if self.is_admin:
            if owner_filter:
                return "owner = %s", [owner_filter]
            return "TRUE", []
        return "owner = %s", [self.username]

    def can_open(self, job: Mapping) -> bool:
        return self.is_admin or job["owner"] == self.username

    def can_rerun(self, job: Mapping) -> bool:
        """重新分析 is for the job owner only; callers also require usable inputs."""
        return job["owner"] == self.username

    def can_cancel(self, job: Mapping) -> bool:
        """任务取消 applies to 排队中 / 分析中 jobs; administrators may cancel anyone's."""
        if job["status"] not in CANCELLABLE_LISTED_STATUSES:
            return False
        return self.is_admin or job["owner"] == self.username

    def gate(self, endpoint: str | None, path_is_api: bool) -> GateDecision:
        """改密门禁: while a password change is due, only change/logout are open."""
        if not self.must_change_password:
            return "allow"
        if endpoint in ALLOWED_ENDPOINTS_WHEN_MUST_CHANGE:
            return "allow"
        return "api_forbid" if path_is_api else "redirect"


_ANONYMOUS_STATE = AccountState(enabled=False, role=ROLE_USER, must_change_password=False)


def viewer_for(username: str | None) -> Viewer:
    """Resolve a 查看者 by username (cached per request when inside one)."""
    from flask import g, has_request_context

    name = username or ""
    cache = None
    if has_request_context():
        cache = g.setdefault("_viewers", {})
        if name in cache:
            return cache[name]
    state = _directory().lookup(name) if name else None
    state = state or _ANONYMOUS_STATE
    viewer = Viewer(
        username=name,
        role=state.role,
        enabled=state.enabled,
        must_change_password=state.must_change_password,
    )
    if cache is not None:
        cache[name] = viewer
    return viewer


def current_viewer() -> Viewer:
    """The 查看者 of the current request (anonymous when nobody is logged in)."""
    from flask import session

    return viewer_for(session.get("username"))


def forget_viewer(username: str | None = None) -> None:
    """Drop the per-request cache after changing account state in the same request."""
    from flask import g, has_request_context

    if not has_request_context():
        return
    cache = g.get("_viewers")
    if not cache:
        return
    if username is None:
        cache.clear()
    else:
        cache.pop(username, None)


def is_admin(username: str | None) -> bool:
    return viewer_for(username).is_admin


def owned_job(job_id: str, owner: str | None = None) -> Mapping:
    """Load a job the viewer may open, or abort 404.

    With ``owner`` omitted the session account is the viewer and administrators
    may open any job; with an explicit ``owner`` only that owner's job matches.
    """
    from flask import abort, session

    from web.infra.pg import connection, execute

    try:
        uuid.UUID(str(job_id))
    except (TypeError, ValueError, AttributeError):
        abort(404)
    username = owner if owner is not None else session["username"]
    with connection() as db:
        if owner is None and viewer_for(username).is_admin:
            row = execute(db, "SELECT * FROM jobs WHERE id = %s", (job_id,)).fetchone()
        else:
            row = execute(
                db,
                "SELECT * FROM jobs WHERE id = %s AND owner = %s",
                (job_id, username),
            ).fetchone()
    if row is None:
        abort(404)
    return row
