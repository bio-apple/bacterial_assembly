"""改密门禁: allow / redirect / api_forbid when session must change password."""

from __future__ import annotations

import os
from typing import Literal

GateDecision = Literal["allow", "redirect", "api_forbid"]

ALLOWED_ENDPOINTS = frozenset({"change_password", "change_password_post", "logout"})


def session_must_change(username: str | None) -> bool:
    """Whether the account must change password (PostgreSQL persistence)."""
    if not username or not os.environ.get("DATABASE_URL", "").strip():
        return False
    from web.users_store import user_must_change_password

    return user_must_change_password(username)


def gate(endpoint: str | None, path_is_api: bool, *, username: str | None = None) -> GateDecision:
    """Return gate decision for a logged-in request under 改密门禁."""
    if not session_must_change(username):
        return "allow"
    if endpoint in ALLOWED_ENDPOINTS:
        return "allow"
    return "api_forbid" if path_is_api else "redirect"
