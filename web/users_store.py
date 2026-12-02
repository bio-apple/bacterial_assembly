"""Load and persist application accounts in PostgreSQL (ADR 0029)."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from werkzeug.security import check_password_hash, generate_password_hash

from web.account_validation import require_password_length
from web.pg import connection

logger = logging.getLogger(__name__)

_USERNAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def validate_user_entry(username: object, password_hash: object) -> tuple[str, str]:
    if (
        not isinstance(username, str)
        or not _USERNAME.fullmatch(username)
        or not isinstance(password_hash, str)
        or not password_hash.startswith(("scrypt:", "pbkdf2:"))
    ):
        raise RuntimeError("Invalid username or password hash")
    return username, password_hash


def hash_password(password: str) -> str:
    require_password_length(password)
    return generate_password_hash(password, method="scrypt")


def ensure_platform_admin() -> None:
    """Create the admin account once. An existing row keeps its password."""
    from web.platform_admin import (
        PLATFORM_ADMIN_INITIAL_PASSWORD,
        PLATFORM_ADMIN_USERNAME,
    )

    if fetch_user(PLATFORM_ADMIN_USERNAME):
        return
    password_hash = generate_password_hash(
        PLATFORM_ADMIN_INITIAL_PASSWORD, method="scrypt"
    )
    username, password_hash = validate_user_entry(
        PLATFORM_ADMIN_USERNAME, password_hash
    )
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (username, password_hash, disabled)
                VALUES (%s, %s, false)
                ON CONFLICT (username) DO NOTHING
                """,
                (username, password_hash),
            )


def fetch_user(username: str) -> dict[str, Any] | None:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT username, password_hash, created_at, updated_at, disabled "
                "FROM users WHERE username = %s",
                (username,),
            )
            row = cur.fetchone()
    if not row:
        return None
    validate_user_entry(row["username"], row["password_hash"])
    return dict(row)


def verify_credentials(username: str, password: str) -> bool:
    row = fetch_user(username)
    if not row or row.get("disabled"):
        return False
    try:
        return check_password_hash(row["password_hash"], password)
    except ValueError:
        return False


def is_user_enabled(username: str) -> bool:
    row = fetch_user(username)
    return row is not None and not bool(row.get("disabled"))


def list_user_accounts() -> list[dict[str, Any]]:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT username, created_at, updated_at, disabled "
                "FROM users ORDER BY username"
            )
            return [dict(row) for row in cur.fetchall()]


def create_account(username: str, password: str) -> None:
    password_hash = hash_password(password)
    username, password_hash = validate_user_entry(username, password_hash)
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (username, password_hash, disabled)
                VALUES (%s, %s, false)
                """,
                (username, password_hash),
            )


def set_account_password(username: str, password: str) -> None:
    username, password_hash = validate_user_entry(username, hash_password(password))
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE users
                SET password_hash = %s, updated_at = now()
                WHERE username = %s
                """,
                (password_hash, username),
            )
            if cur.rowcount < 1:
                raise LookupError(username)


def set_account_disabled(username: str, disabled: bool) -> None:
    if not isinstance(username, str) or not _USERNAME.fullmatch(username):
        raise RuntimeError("Invalid username")
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE users
                SET disabled = %s, updated_at = now()
                WHERE username = %s
                """,
                (disabled, username),
            )
            if cur.rowcount < 1:
                raise LookupError(username)


def load_users_map() -> dict[str, str]:
    """Return ``{username: password_hash}`` from PostgreSQL (enabled accounts only)."""
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT username, password_hash FROM users "
                "WHERE disabled = false ORDER BY username"
            )
            rows = cur.fetchall()
    users: dict[str, str] = {}
    for row in rows:
        username, password_hash = validate_user_entry(row["username"], row["password_hash"])
        users[username] = password_hash
    return users


def upsert_users(users: dict[str, str]) -> int:
    """Insert or update password hashes. Returns number of rows written."""
    if not users:
        return 0
    written = 0
    with connection() as conn:
        with conn.cursor() as cur:
            for username, password_hash in users.items():
                username, password_hash = validate_user_entry(username, password_hash)
                cur.execute(
                    """
                    INSERT INTO users (username, password_hash)
                    VALUES (%s, %s)
                    ON CONFLICT (username) DO UPDATE
                    SET password_hash = EXCLUDED.password_hash,
                        updated_at = now()
                    """,
                    (username, password_hash),
                )
                written += 1
    return written


def parse_users_json(path: Path) -> dict[str, str]:
    try:
        contents = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError("Cannot load users file: {}".format(path)) from error
    raw = contents.get("users") if isinstance(contents, dict) else None
    if not isinstance(raw, dict) or not raw:
        raise RuntimeError("Users file must contain a non-empty 'users' object")
    users: dict[str, str] = {}
    for username, password_hash in raw.items():
        username, password_hash = validate_user_entry(username, password_hash)
        users[username] = password_hash
    return users


def import_users_json(path: Path) -> int:
    users = parse_users_json(path)
    count = upsert_users(users)
    logger.info("Imported %s account(s) from %s into PostgreSQL", count, path)
    return count


def resolve_users(
    *,
    configured: dict[str, str] | None = None,
    users_file: Path | None = None,
    import_file_if_empty: bool = True,
) -> dict[str, str]:
    """
    Resolve the in-memory users map for Flask.

    Priority:
    1. Explicit ``configured`` (tests / create_app override)
    2. Rows already in PostgreSQL
    3. One-shot import from ``users_file`` when the table is empty
    """
    if configured:
        for username, password_hash in configured.items():
            validate_user_entry(username, password_hash)
        return dict(configured)

    users = load_users_map()
    if users:
        return users

    if import_file_if_empty and users_file is not None and users_file.is_file():
        import_users_json(users_file)
        users = load_users_map()
        if users:
            return users

    raise RuntimeError(
        "No application accounts in PostgreSQL. Import with "
        "'python -m web.migrate_users_json --users /path/to/users.json' "
        "or set USERS in create_app test_config."
    )
