"""Unit tests for the web.infra.pg helpers and PG-only defaults (no database needed)."""

import json
import os
import re
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from web.infra.pg import json_dict_row, json_safe

ROOT = Path(__file__).resolve().parents[1]


class JsonSafeTests(unittest.TestCase):
    def test_json_safe_coerces_uuid_datetime_decimal(self):
        value = uuid.uuid4()
        self.assertEqual(json_safe(value), str(value))
        stamp = datetime(2026, 1, 2, 3, 4, 5, 123000, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(json_safe(stamp), "2026-01-01T19:04:05.123Z")

    def test_json_dict_row_returns_plain_dict_with_safe_values(self):
        class Column:
            def __init__(self, name):
                self.name = name

        class Cursor:
            description = [Column("id"), Column("n")]

        value = uuid.uuid4()
        row = json_dict_row(Cursor())((value, 3))
        self.assertIs(type(row), dict)
        self.assertEqual(row, {"id": str(value), "n": 3})


class SingleAccessLayerTests(unittest.TestCase):
    def test_removed_modules_are_not_importable_or_referenced(self):
        for name in ("db_pg_compat", "worker", "steps"):
            self.assertFalse((ROOT / "web" / (name + ".py")).exists(), name)
        pattern = re.compile(r"web\.(db_pg_compat|worker|steps)\b|from web import (worker|steps)")
        offenders = []
        for folder in ("web", "scripts"):
            for path in (ROOT / folder).rglob("*.py"):
                if pattern.search(path.read_text(encoding="utf-8")):
                    offenders.append(str(path.relative_to(ROOT)))
        self.assertEqual(offenders, [])

    def test_web_sql_uses_percent_s_placeholders(self):
        offenders = []
        for path in (ROOT / "web").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if re.search(r"(?:=|>=|<=|LIMIT|OFFSET|VALUES \() \?[ ,)\"]", text):
                offenders.append(path.name)
        self.assertEqual(offenders, [])


class SerializeJobTests(unittest.TestCase):
    def test_serialize_job_is_json_safe_for_postgres_types(self):
        import json

        from web.read_models.job_serialize import serialize_job

        stamp = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        row = {
            "id": uuid.uuid4(),
            "module_id": "genome-assembly",
            "status": "queued",
            "assemblers": json.dumps(["spades"]),
            "threads": 2,
            "archive_path": None,
            "sample": "s1",
            "owner": "alice",
            "rerun_of": uuid.uuid4(),
            "created_at": stamp,
            "updated_at": stamp,
            "started_at": None,
            "completed_at": None,
            "heartbeat_at": stamp,
            "cancel_requested_at": None,
            "archived_at": None,
            "error": None,
        }
        payload = serialize_job(row)
        json.dumps(payload)  # must not raise
        self.assertEqual(payload["id"], str(row["id"]))
        self.assertEqual(payload["created_at"], "2026-01-02T03:04:05.000Z")
        self.assertEqual(payload["rerun_of"], str(row["rerun_of"]))


class TaskBackendDefaultTests(unittest.TestCase):
    def test_default_and_empty_are_postgres_rq(self):
        from web.tasks.task_backend import task_backend

        with mock.patch.dict(os.environ, {"TASK_BACKEND": ""}):
            self.assertEqual(task_backend(), "postgres_rq")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TASK_BACKEND", None)
            self.assertEqual(task_backend(), "postgres_rq")

    def test_unsupported_backend_is_rejected(self):
        from web.tasks.task_backend import task_backend

        for value in ("unsupported", "legacy"):
            with mock.patch.dict(os.environ, {"TASK_BACKEND": value}):
                with self.assertRaises(RuntimeError) as caught:
                    task_backend()
                self.assertIn("TASK_BACKEND must be postgres_rq", str(caught.exception))

    def test_web_runtime_always_requires_database_and_redis(self):
        from web.infra.runtime_config import RuntimeConfigError, validate_web_runtime

        env = {"ASSEMBLY_WEB_SECRET": "x" * 40}
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(RuntimeConfigError):
                validate_web_runtime()
        env["DATABASE_URL"] = "postgresql://u:p@h/db"
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(RuntimeConfigError):
                validate_web_runtime()
        env["REDIS_URL"] = "redis://h/0"
        with mock.patch.dict(os.environ, env, clear=True):
            validate_web_runtime()


if __name__ == "__main__":
    unittest.main()
