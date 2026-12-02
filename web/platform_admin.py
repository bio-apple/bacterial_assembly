"""The platform administrator is the fixed account named admin."""

from __future__ import annotations

PLATFORM_ADMIN_USERNAME = "admin"
PLATFORM_ADMIN_INITIAL_PASSWORD = "123456"


def is_platform_admin(username: str | None) -> bool:
    return username == PLATFORM_ADMIN_USERNAME
