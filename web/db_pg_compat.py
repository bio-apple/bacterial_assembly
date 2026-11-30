"""Thin PostgreSQL adapter for legacy ``db.execute("... ? ...", params)`` call sites.

ADR 0029: PostgreSQL is the only business database. The Web layer historically
used sqlite-style ``?`` placeholders and ``sqlite3.Row`` rows; this module keeps
those call sites working against psycopg 3 without a rewrite:

* ``?`` placeholders are rewritten to ``%s`` (literal ``%`` is escaped, ``??`` is a
  literal ``?``, single-quoted strings are left alone).
* A few SQLite idioms are rewritten (``strftime(... 'now')`` -> ``NOW()``,
  ``instr`` -> ``strpos``, ``BEGIN IMMEDIATE`` -> no-op; psycopg already opens a
  transaction on first statement).
* Rows are ``dict`` subclasses: ``row["col"]``, ``row.keys()`` and ``row[0]`` work.
  ``uuid.UUID`` values become ``str`` and ``datetime`` values become UTC ISO-8601
  strings so templates / ``jsonify`` keep working unchanged.

Do not use this for worker-side code; that code talks to ``web.pg`` with ``%s``.
"""

from __future__ import annotations

import re
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Iterator, Sequence

try:
    import psycopg
except ImportError as error:  # pragma: no cover - requirements-web.txt installs it
    raise RuntimeError(
        "psycopg is required for PostgreSQL access; pip install 'psycopg[binary]'"
    ) from error

# Shared exception aliases so call sites do not import psycopg directly.
DatabaseError = psycopg.Error
IntegrityError = psycopg.IntegrityError
UniqueViolation = psycopg.errors.UniqueViolation

_STRFTIME_NOW = re.compile(
    r"strftime\(\s*'%Y-%m-%dT%H:%M:%fZ'\s*,\s*'now'\s*\)", re.IGNORECASE
)
_BEGIN = re.compile(r"^\s*BEGIN(\s+(IMMEDIATE|DEFERRED|EXCLUSIVE))?\s*;?\s*$", re.IGNORECASE)
_INSTR = re.compile(r"\binstr\s*\(", re.IGNORECASE)


def translate_sql(sql: str) -> str | None:
    """Return psycopg-ready SQL, or ``None`` when the statement must be a no-op."""
    if _BEGIN.match(sql):
        return None
    sql = _STRFTIME_NOW.sub("NOW()", sql)
    sql = _INSTR.sub("strpos(", sql)
    out: list[str] = []
    in_string = False
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        if char == "'":
            in_string = not in_string
            out.append(char)
        elif char == "%":
            out.append("%%")
        elif char == "?" and not in_string:
            if index + 1 < length and sql[index + 1] == "?":
                out.append("?")
                index += 1
            else:
                out.append("%s")
        else:
            out.append(char)
        index += 1
    return "".join(out)


def _iso(value: datetime) -> str:
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc)
    return value.replace(tzinfo=None).isoformat(timespec="milliseconds") + "Z"


def json_safe(value: Any) -> Any:
    """Coerce a single DB value to a JSON-safe Python value."""
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return _iso(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, memoryview):
        return bytes(value)
    return value


class PgRow(dict):
    """dict row that also supports positional access (``row[0]``)."""

    __slots__ = ()

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return list(self.values())[key]
        return super().__getitem__(key)


def pg_row_factory(cursor):
    names = [column.name for column in (cursor.description or [])]

    def make_row(values: Sequence[Any]) -> PgRow:
        return PgRow(zip(names, (json_safe(value) for value in values)))

    return make_row


class _NoopCursor:
    rowcount = 0
    description = None

    def fetchone(self):
        return None

    def fetchall(self) -> list:
        return []

    def fetchmany(self, size: int = 0) -> list:
        return []

    def __iter__(self):
        return iter(())

    def close(self) -> None:
        return None


class PgCursor:
    """Cursor-like wrapper returned by :meth:`PgConnection.execute`."""

    def __init__(self, cursor):
        self._cursor = cursor

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    @property
    def description(self):
        return self._cursor.description

    def fetchone(self):
        if self._cursor.description is None:
            return None
        return self._cursor.fetchone()

    def fetchall(self) -> list:
        if self._cursor.description is None:
            return []
        return self._cursor.fetchall()

    def fetchmany(self, size: int = 1) -> list:
        if self._cursor.description is None:
            return []
        return self._cursor.fetchmany(size)

    def __iter__(self):
        if self._cursor.description is None:
            return iter(())
        return iter(self._cursor)

    def close(self) -> None:
        self._cursor.close()


class PgConnection:
    """Wraps a psycopg connection; the owner (pool context) commits/rolls back."""

    def __init__(self, raw):
        self._raw = raw

    @property
    def raw(self):
        return self._raw

    def execute(self, sql: str, params: Sequence[Any] | None = None):
        translated = translate_sql(sql)
        if translated is None:
            return _NoopCursor()
        cursor = self._raw.cursor(row_factory=pg_row_factory)
        try:
            cursor.execute(translated, tuple(params) if params is not None else ())
        except Exception:
            cursor.close()
            raise
        return PgCursor(cursor)

    @contextmanager
    def savepoint(self) -> Iterator[None]:
        """Nested transaction (SAVEPOINT) so a handled error keeps the outer tx usable."""
        with self._raw.transaction():
            yield

    def commit(self) -> None:
        self._raw.commit()

    def rollback(self) -> None:
        self._raw.rollback()

    def close(self) -> None:
        self._raw.close()


@contextmanager
def connection() -> Iterator[PgConnection]:
    """Pooled PostgreSQL connection; commits on success and rolls back on error."""
    from web import pg

    with pg.connection() as raw:
        yield PgConnection(raw)
