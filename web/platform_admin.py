"""Platform administrators: the built-in account named admin plus accounts with role admin."""

from __future__ import annotations

import os

PLATFORM_ADMIN_USERNAME = "admin"
PLATFORM_ADMIN_INITIAL_PASSWORD = "123456"

ROLE_USER = "user"
ROLE_ADMIN = "admin"
ROLES = (ROLE_USER, ROLE_ADMIN)
ROLE_LABELS = {ROLE_USER: "普通用户", ROLE_ADMIN: "管理员"}


def is_builtin_admin(username: str | None) -> bool:
    """The fixed account named admin; it can never be disabled, deleted or demoted."""
    return username == PLATFORM_ADMIN_USERNAME


def is_platform_admin(username: str | None) -> bool:
    """Whether ``username`` may use administrator features.

    The built-in ``admin`` always qualifies. Other accounts qualify when their
    PostgreSQL row is enabled and has role ``admin``. Without a database
    (unit tests using an in-memory USERS map) only the built-in account does.
    """
    if not username:
        return False
    if is_builtin_admin(username):
        return True
    if not os.environ.get("DATABASE_URL", "").strip():
        return False
    from web.users_store import account_role_if_enabled

    return account_role_if_enabled(username) == ROLE_ADMIN
