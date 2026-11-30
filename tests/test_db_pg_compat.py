"""Unit tests for the PostgreSQL compat layer and PG-only defaults (no database needed)."""

import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest import mock

from web.db_pg_compat import PgRow, json_safe, translate_sql


class TranslateSqlTests(unittest.TestCase):
    def test_question_marks_become_percent_s(self):
        self.assertEqual(
            translate_sql("SELECT * FROM jobs WHERE id = ? AND owner = ?"),
            "SELECT * FROM jobs WHERE id = %s AND owner = %s",
        )

    def test_literal_question_mark_in_string_and_double_question_mark(self):
        self.assertEqual(translate_sql("SELECT 'a?b', ?"), "SELECT 'a?b', %s")
        self.assertEqual(translate_sql("SELECT data ?? 'k'"), "SELECT data ? 'k'")

    def test_percent_is_escaped(self):
        self.assertEqual(
            translate_sql("SELECT * FROM t WHERE name LIKE '%x' AND a = ?"),
            "SELECT * FROM t WHERE name LIKE '%%x' AND a = %s",
        )

    def test_strftime_now_becomes_now(self):
        sql = "UPDATE notices SET read_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?"
        self.assertEqual(
            translate_sql(sql), "UPDATE notices SET read_at = NOW() WHERE id = %s"
        )

    def test_instr_becomes_strpos(self):
        self.assertEqual(
            translate_sql("SELECT 1 WHERE instr(sample, ?) > 0"),
            "SELECT 1 WHERE strpos(sample, %s) > 0",
        )

    def test_begin_immediate_is_noop(self):
        self.assertIsNone(translate_sql("BEGIN IMMEDIATE"))
        self.assertIsNone(translate_sql("  begin  "))


class RowTests(unittest.TestCase):
    def test_row_supports_name_index_and_keys(self):
        row = PgRow([("id", "a"), ("total", 3)])
        self.assertEqual(row["id"], "a")
        self.assertEqual(row[1], 3)
        self.assertEqual(list(row.keys()), ["id", "total"])
        self.assertIn("id", row.keys())

    def test_json_safe_coerces_uuid_datetime_decimal(self):
        value = uuid.uuid4()
        self.assertEqual(json_safe(value), str(value))
        stamp = datetime(2026, 1, 2, 3, 4, 5, 123000, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(json_safe(stamp), "2026-01-01T19:04:05.123Z")


class SerializeJobTests(unittest.TestCase):
    def test_serialize_job_is_json_safe_for_postgres_types(self):
        import json

        from web.job_serialize import serialize_job

        stamp = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        row = {
            "id": uuid.uuid4(),
            "module_id": "bacterial-assembly",
            "status": "queued",
            "assemblers": json.dumps(["spades"]),
            "threads": 2,
            "archive_path": None,
            "sample": "s1",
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
        from web.task_backend import task_backend

        with mock.patch.dict(os.environ, {"TASK_BACKEND": ""}):
            self.assertEqual(task_backend(), "postgres_rq")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TASK_BACKEND", None)
            self.assertEqual(task_backend(), "postgres_rq")

    def test_sqlite_backend_is_rejected(self):
        from web.task_backend import task_backend

        for value in ("sqlite", "legacy"):
            with mock.patch.dict(os.environ, {"TASK_BACKEND": value}):
                with self.assertRaises(RuntimeError) as caught:
                    task_backend()
                self.assertIn("migrate_sqlite_to_postgres", str(caught.exception))

    def test_web_runtime_always_requires_database_and_redis(self):
        from web.runtime_config import RuntimeConfigError, validate_web_runtime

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


class MigrateStepHeuristicTests(unittest.TestCase):
    def test_step_type_and_status_mapping(self):
        from web.migrate_sqlite_to_postgres import map_step_status, step_type_for

        self.assertEqual(step_type_for("fastp"), "fastp")
        self.assertEqual(step_type_for("spades"), "assembly")
        self.assertEqual(step_type_for("spades:quast:original"), "quast")
        self.assertEqual(step_type_for("quast:spades"), "quast")
        self.assertEqual(step_type_for("comparison"), "summary")
        self.assertEqual(map_step_status("queued", "running"), "queued")
        self.assertEqual(map_step_status(None, "queued"), "pending")
        self.assertEqual(map_step_status("queued", "failed"), "skipped")
        self.assertEqual(map_step_status("running", "failed"), "failed")
        self.assertEqual(map_step_status("running", "cancelled"), "cancelled")
        self.assertEqual(map_step_status("succeeded", "failed"), "succeeded")


if __name__ == "__main__":
    unittest.main()
