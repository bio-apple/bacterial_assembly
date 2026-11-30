"""PostgreSQL access helpers (psycopg + psycopg_pool)."""

from __future__ import annotations

import os
import threading
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Iterator, Sequence

try:
    import psycopg as _psycopg_module
except ImportError as error:  # pragma: no cover - requirements-web.txt installs it
    raise RuntimeError(
        "psycopg is required for PostgreSQL access; pip install 'psycopg[binary]'"
    ) from error

# Exception aliases so callers do not import psycopg directly.
DatabaseError = _psycopg_module.Error
IntegrityError = _psycopg_module.IntegrityError
UniqueViolation = _psycopg_module.errors.UniqueViolation

_POOL_LOCK = threading.Lock()
_pool = None
_pool_pid: int | None = None
_pool_url: str | None = None


def database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    return url


def _psycopg():
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as error:
        raise RuntimeError(
            "psycopg is required for PostgreSQL access; pip install 'psycopg[binary]'"
        ) from error
    return psycopg, dict_row


def _pool_class():
    try:
        from psycopg_pool import ConnectionPool
    except ImportError as error:
        raise RuntimeError(
            "psycopg_pool is required for PostgreSQL pooling; pip install psycopg-pool"
        ) from error
    return ConnectionPool


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as error:
        raise RuntimeError("{} must be an integer".format(name)) from error
    if value < 1:
        raise RuntimeError("{} must be at least 1".format(name))
    return value


def _connection_kwargs() -> dict:
    _, dict_row = _psycopg()
    # Business timestamps are stored and compared in UTC (AGENTS §3.3).
    return {"row_factory": dict_row, "options": "-c timezone=UTC"}


def connect(**kwargs):
    """Open a standalone (unpooled) connection with dict rows."""
    psycopg, dict_row = _psycopg()
    kwargs.setdefault("row_factory", dict_row)
    return psycopg.connect(database_url(), **kwargs)


def get_pool():
    """Return the per-process connection pool (recreated after fork or URL change)."""
    global _pool, _pool_pid, _pool_url
    url = database_url()
    pid = os.getpid()
    with _POOL_LOCK:
        if _pool is not None and (_pool_pid != pid or _pool_url != url):
            if _pool_pid == pid:
                _pool.close()
            # After fork the parent's sockets belong to the parent: just drop them.
            _pool = None
        if _pool is None:
            pool_class = _pool_class()
            pool = pool_class(
                url,
                min_size=_env_int("PG_POOL_MIN_SIZE", 1),
                max_size=_env_int("PG_POOL_MAX_SIZE", 10),
                timeout=_env_int("PG_POOL_TIMEOUT", 30),
                kwargs=_connection_kwargs(),
                check=pool_class.check_connection,
                open=False,
            )
            pool.open(wait=True, timeout=_env_int("PG_POOL_TIMEOUT", 30))
            _pool = pool
            _pool_pid = pid
            _pool_url = url
        return _pool


def close_pool() -> None:
    global _pool, _pool_pid, _pool_url
    with _POOL_LOCK:
        if _pool is not None and _pool_pid == os.getpid():
            _pool.close()
        _pool = None
        _pool_pid = None
        _pool_url = None


@contextmanager
def connection(**kwargs) -> Iterator:
    """Pooled connection; commits on success, rolls back on error, returns to pool.

    Extra keyword arguments (e.g. ``autocommit``) bypass the pool and use a
    dedicated connection that is closed on exit.
    """
    if kwargs:
        conn = connect(**kwargs)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return
    with get_pool().connection() as conn:
        yield conn


@contextmanager
def cursor(**kwargs) -> Iterator:
    with connection(**kwargs) as conn:
        with conn.cursor() as cur:
            yield cur


def json_safe(value: Any) -> Any:
    """JSON-safe scalar: PostgreSQL returns UUID/datetime/Decimal objects."""
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value.isoformat(timespec="milliseconds") + "Z"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, memoryview):
        return bytes(value)
    return value


def json_dict_row(cursor):
    """Row factory: plain ``dict`` rows whose scalars are already JSON-safe."""
    names = [column.name for column in (cursor.description or [])]

    def make_row(values: Sequence[Any]) -> dict:
        return dict(zip(names, (json_safe(value) for value in values)))

    return make_row


def execute(conn, sql: str, params: Sequence[Any] | None = None):
    """Run ``sql`` (``%s`` placeholders) on ``conn`` and return the cursor.

    Rows are ``dict`` objects with JSON-safe scalars (UUID -> str, datetime -> UTC
    ISO-8601). The caller's ``connection()`` context owns commit and rollback.
    """
    cur = conn.cursor(row_factory=json_dict_row)
    try:
        cur.execute(sql, tuple(params) if params is not None else ())
    except Exception:
        cur.close()
        raise
    return cur
