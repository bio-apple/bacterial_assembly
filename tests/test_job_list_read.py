"""Unit tests for the 任务列表 read model (no PostgreSQL)."""

from __future__ import annotations

import unittest
from contextlib import contextmanager
from unittest import mock

from flask import Flask
from werkzeug.exceptions import HTTPException

from web.read_models.job_list_read import (
    ExportTooLarge,
    _csv_text,
    export_jobs_csv,
    history_options,
    history_order_by,
    history_query,
    history_where,
)


class JobListReadTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)

    def test_history_order_by_nulls_last_and_id_tiebreak(self):
        self.assertEqual(
            history_order_by("runtime", "asc"),
            "EXTRACT(EPOCH FROM (COALESCE(completed_at, now()) - started_at)) ASC NULLS LAST, id DESC",
        )

    def test_history_options_rejects_invalid_values(self):
        with self.app.test_request_context():
            for args, message in (
                ({"sort": "nope"}, "没有这个排序列。"),
                ({"dir": "sideways"}, "排序方向不正确。"),
                ({"size": "99"}, "每页条数不正确。"),
            ):
                with self.assertRaises(HTTPException) as ctx:
                    history_options(args)
                self.assertEqual(ctx.exception.code, 400)
                self.assertIn(message, ctx.exception.description)

    def test_history_query_omits_defaults(self):
        filters = {
            "q": "",
            "assemblers": ["spades"],
            "module": "",
            "status": "",
            "owner": "",
            "start": "",
            "end": "",
        }
        options = {"sort": "created", "dir": "desc", "size": 50}
        query = history_query(filters, options)
        self.assertEqual(query.get("assembler"), ["spades"])
        self.assertNotIn("sort", query)
        self.assertNotIn("size", query)

    def test_history_where_search_and_assembler(self):
        where, params = history_where(
            "alice",
            {"q": "AbC", "assemblers": ["spades", "megahit"], "owner": ""},
        )
        self.assertIn("strpos(lower(sample)", where)
        self.assertIn("assemblers::jsonb", where)
        self.assertIn("abc", params)
        self.assertIn('["spades"]', params)
        self.assertIn('["megahit"]', params)

    def test_csv_text_neutralises_formula_prefixes(self):
        self.assertEqual(_csv_text("=1+1"), "'=1+1")
        self.assertEqual(_csv_text("+123"), "'+123")
        self.assertEqual(_csv_text("sample"), "sample")

    def test_export_jobs_csv_includes_bom_and_escapes_sample(self):
        row = {
            "id": "00000000-0000-4000-8000-000000000001",
            "sample": "=evil",
            "module_id": "bacterial-assembly",
            "assemblers": '["spades"]',
            "owner": "alice",
            "status": "queued",
            "created_at": "2020-01-01T00:00:00+00:00",
            "started_at": None,
            "completed_at": None,
        }

        @contextmanager
        def fake_connection():
            yield object()

        captured = []

        def fake_execute(_db, sql, params):
            captured.append((sql, params))

            class Result:
                def fetchall(self_nonlocal):
                    return [row]

            return Result()

        modules = {"bacterial-assembly": {"name": "基因组 de novo 组装", "code": "BA"}}
        with mock.patch("web.read_models.job_list_read.execute", side_effect=fake_execute):
            body = export_jobs_csv(
                fake_connection,
                viewer="alice",
                filters={"owner": "", "assemblers": [], "q": ""},
                sort="created",
                direction="desc",
                modules=modules,
            )
        self.assertTrue(body.startswith("\ufeff"))
        self.assertIn("'=evil", body)
        self.assertIn("基因组 de novo 组装", body)

    def test_export_jobs_csv_raises_when_over_limit(self):
        rows = [{"id": str(i)} for i in range(3)]

        @contextmanager
        def fake_connection():
            yield object()

        def fake_execute(_db, _sql, params):
            limit = params[-1]

            class Result:
                def fetchall(self_nonlocal):
                    return rows[: limit]

            return Result()

        with mock.patch("web.read_models.job_list_read.execute", side_effect=fake_execute):
            with self.assertRaises(ExportTooLarge):
                export_jobs_csv(
                    fake_connection,
                    viewer="alice",
                    filters={"owner": "", "assemblers": [], "q": ""},
                    sort="created",
                    direction="desc",
                    modules={},
                    limit=2,
                )


if __name__ == "__main__":
    unittest.main()