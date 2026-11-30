"""PostgreSQL access helpers (psycopg + psycopg_pool)."""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from typing import Iterator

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
