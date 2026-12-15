"""Shared account naming and password policy (no database I/O)."""

from __future__ import annotations

import re

_USERNAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
MIN_PASSWORD_LENGTH = 12


def normalize_username(username: object) -> str:
    if not isinstance(username, str) or not _USERNAME.fullmatch(username):
        raise RuntimeError("Invalid username")
    return username


def require_password_length(password: str) -> None:
    """Length-only check; prefer require_password_policy when username is known."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"密码至少需要 {MIN_PASSWORD_LENGTH} 个字符。")


def require_password_policy(password: str, *, username: str | None = None) -> None:
    require_password_length(password)
    from web.accounts.constants import PLATFORM_ADMIN_INITIAL_PASSWORD

    if password == PLATFORM_ADMIN_INITIAL_PASSWORD:
        raise ValueError("密码不能使用初始口令。")
    if username is not None and password == username:
        raise ValueError("密码不能与用户名相同。")
