"""Load and persist application accounts in PostgreSQL."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from werkzeug.security import check_password_hash, generate_password_hash

from web.accounts.account_validation import require_password_policy
from web.infra.pg import connection
from web.accounts.constants import ROLE_ADMIN, ROLE_USER, ROLES

logger = logging.getLogger(__name__)

_USERNAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_USER_COLUMNS = (
    "username, password_hash, created_at, updated_at, disabled, "
    "must_change_password, role"
)


def validate_user_entry(username: object, password_hash: object) -> tuple[str, str]:
    if (
        not isinstance(username, str)
        or not _USERNAME.fullmatch(username)
        or not isinstance(password_hash, str)
        or not password_hash.startswith(("scrypt:", "pbkdf2:"))
    ):
        raise RuntimeError("Invalid username or password hash")
    return username, password_hash


def hash_password(password: str, *, username: str | None = None) -> str:
    require_password_policy(password, username=username)
    return generate_password_hash(password, method="scrypt")


def ensure_platform_admin() -> None:
    """Create the admin account once. An existing row keeps its password."""
    from web.accounts.constants import (
        PLATFORM_ADMIN_INITIAL_PASSWORD,
        PLATFORM_ADMIN_USERNAME,
        ROLE_ADMIN,
    )

    existing = fetch_user(PLATFORM_ADMIN_USERNAME)
    if existing:
        if existing.get("role") != ROLE_ADMIN:
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE users SET role = %s WHERE username = %s",
                        (ROLE_ADMIN, PLATFORM_ADMIN_USERNAME),
                    )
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
                INSERT INTO users (
                    username, password_hash, disabled, must_change_password, role
                )
                VALUES (%s, %s, false, true, %s)
                ON CONFLICT (username) DO NOTHING
                """,
                (username, password_hash, ROLE_ADMIN),
            )


def fetch_user(username: str) -> dict[str, Any] | None:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT {_USER_COLUMNS} FROM users WHERE username = %s",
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


def user_must_change_password(username: str) -> bool:
    row = fetch_user(username)
    return bool(row and row.get("must_change_password"))


def list_user_accounts() -> list[dict[str, Any]]:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT username, created_at, updated_at, disabled, "
                "must_change_password, role FROM users ORDER BY username"
            )
            return [dict(row) for row in cur.fetchall()]


def normalize_role(role: object) -> str:
    """Return ``role`` when it is a known role, else raise ValueError."""
    if role not in ROLES:
        raise ValueError("角色无效，请选择普通用户或管理员。")
    return role  # type: ignore[return-value]


def account_role(username: str) -> str | None:
    """Role of any account (enabled or not), or None when it does not exist."""
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT role FROM users WHERE username = %s", (username,))
            row = cur.fetchone()
    return row["role"] if row else None


def account_role_if_enabled(username: str) -> str | None:
    """Role of an enabled account, or None when missing or disabled."""
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT role FROM users WHERE username = %s AND disabled = false",
                (username,),
            )
            row = cur.fetchone()
    return row["role"] if row else None


def create_account(username: str, password: str, role: str = ROLE_USER) -> None:
    role = normalize_role(role)
    password_hash = hash_password(password, username=username)
    username, password_hash = validate_user_entry(username, password_hash)
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (
                    username, password_hash, disabled, must_change_password, role
                )
                VALUES (%s, %s, false, true, %s)
                """,
                (username, password_hash, role),
            )


def set_account_password(
    username: str, password: str, *, must_change: bool = True
) -> None:
    username, password_hash = validate_user_entry(
        username, hash_password(password, username=username)
    )
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE users
                SET password_hash = %s,
                    must_change_password = %s,
                    updated_at = now()
                WHERE username = %s
                """,
                (password_hash, must_change, username),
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
