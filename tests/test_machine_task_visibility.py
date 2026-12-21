from __future__ import annotations

import os

import tempfile
import unittest
from functools import wraps
from pathlib import Path
from unittest import mock

os.environ.setdefault("ASSEMBLY_WEB_AUTOCREATE", "0")

from flask import Blueprint, Flask, abort, jsonify, session


class MachineTaskReadTests(unittest.TestCase):
    def test_lists_cross_owner_active_tasks_with_only_allowlisted_metadata(self):
        from web.read_models.machine_task_read import list_machine_active_jobs

        rows = [
            {
                "id": "job-alice",
                "owner": "alice",
                "status": "running",
                "assemblers": '["spades"]',
                "created_at": "2026-12-01T10:00:00Z",
                "updated_at": "2026-12-01T10:03:00Z",
                "started_at": "2026-12-01T10:01:00Z",
                "completed_at": None,
                "sample": "private-sample",
            },
            {
                "id": "job-bob",
                "owner": "bob",
                "status": "queued",
                "assemblers": '["megahit"]',
                "created_at": "2026-12-01T10:02:00Z",
                "updated_at": "2026-12-01T10:02:00Z",
                "started_at": None,
                "completed_at": None,
                "sample": "another-private-sample",
            },
            {
                "id": "job-carol",
                "owner": "carol",
                "status": "cancelling",
                "assemblers": '["spades"]',
                "created_at": "2026-12-01T10:04:00Z",
                "updated_at": "2026-12-01T10:05:00Z",
                "started_at": "2026-12-01T10:04:30Z",
                "completed_at": None,
                "sample": "third-private-sample",
            },
            {
                "id": "job-done",
                "owner": "dana",
                "status": "succeeded",
                "assemblers": '["spades"]',
                "created_at": "2026-12-01T09:00:00Z",
                "updated_at": "2026-12-01T09:30:00Z",
                "started_at": "2026-12-01T09:01:00Z",
                "completed_at": "2026-12-01T09:30:00Z",
                "sample": "finished-private-sample",
            },
            {
                "id": "job-partial",
                "owner": "erin",
                "status": "partial_success",
                "assemblers": '["spades"]',
                "created_at": "2026-12-01T08:00:00Z",
                "updated_at": "2026-12-01T08:30:00Z",
                "started_at": "2026-12-01T08:01:00Z",
                "completed_at": "2026-12-01T08:30:00Z",
                "sample": "partial-private-sample",
            },
            {
                "id": "job-failed",
                "owner": "frank",
                "status": "failed",
                "assemblers": '["spades"]',
                "created_at": "2026-12-01T07:00:00Z",
                "updated_at": "2026-12-01T07:30:00Z",
                "started_at": "2026-12-01T07:01:00Z",
                "completed_at": "2026-12-01T07:30:00Z",
                "sample": "failed-private-sample",
            },
            {
                "id": "job-cancelled",
                "owner": "grace",
                "status": "cancelled",
                "assemblers": '["spades"]',
                "created_at": "2026-12-01T06:00:00Z",
                "updated_at": "2026-12-01T06:30:00Z",
                "started_at": "2026-12-01T06:01:00Z",
                "completed_at": "2026-12-01T06:30:00Z",
                "sample": "cancelled-private-sample",
            },
        ]
        captured = {}

        class Cursor:
            def fetchall(self):
                return [
                    row for row in rows
                    if row["status"] in captured["params"][0]
                ]

        def fake_execute(_db, query, params):
            captured["query"] = query
            captured["params"] = params
            return Cursor()

        progress_by_id = {
            "job-alice": {
                "finished_steps": 1,
                "total_steps": 4,
                "percent": 25,
            },
            "job-bob": {
                "finished_steps": 0,
                "total_steps": 2,
                "percent": 0,
            },
            "job-carol": {
                "finished_steps": 1,
                "total_steps": 2,
                "percent": 50,
            },
        }

        def fake_progress(row):
            return progress_by_id[row["id"]]

        with (
            mock.patch("web.read_models.machine_task_read.execute", side_effect=fake_execute),
            mock.patch(
                "web.read_models.machine_task_read.aggregate_step_progress",
                side_effect=fake_progress,
            ),
        ):
            jobs = list_machine_active_jobs(lambda: mock.MagicMock(
                __enter__=mock.Mock(return_value=object()),
                __exit__=mock.Mock(return_value=False),
            ))

        self.assertEqual(captured["params"], (["queued", "running", "cancelling"],))
        self.assertIn("WHERE status = ANY(%s)", captured["query"])
        self.assertNotIn("owner =", captured["query"])
        select_clause = captured["query"].split("FROM jobs", 1)[0]
        self.assertNotIn("sample", select_clause)
        self.assertEqual([job["username"] for job in jobs], ["alice", "bob", "carol"])
        self.assertEqual([job["status"] for job in jobs], ["running", "queued", "cancelling"])
        self.assertEqual(
            set(jobs[0]),
            {"label", "username", "status", "queued_at", "started_at", "progress"},
        )
        self.assertEqual(jobs[0]["label"], "分析任务")
        self.assertEqual(jobs[0]["progress"], {
            "finished_steps": 1,
            "total_steps": 4,
            "percent": 25,
        })
        self.assertEqual(jobs[1]["progress"]["percent"], 0)
        self.assertEqual(jobs[2]["progress"]["percent"], 50)
        self.assertNotIn("private-sample", repr(jobs))
        self.assertNotIn("job-alice", repr(jobs))


class MachineTaskRouteTests(unittest.TestCase):
    def setUp(self):
        from web.app import create_app

        self._tmp = tempfile.TemporaryDirectory()
        self._old_tempdir = tempfile.tempdir
        app = create_app(
            {
                "SECRET_KEY": "x" * 32,
                "USERS": {"admin": "hash", "alice": "hash"},
                "DATA_ROOT": self._tmp.name,
            }
        )
        self.client = app.test_client()

    def tearDown(self):
        tempfile.tempdir = self._old_tempdir
        self._tmp.cleanup()


    def test_active_task_api_requires_login_and_returns_read_model(self):
        with mock.patch(
            "web.http.routes.api.catalog.list_machine_active_jobs",
            return_value=[{
                "label": "分析任务",
                "username": "bob",
                "status": "running",
                "queued_at": "2026-12-01T10:00:00Z",
                "started_at": "2026-12-01T10:01:00Z",
                "progress": {"finished_steps": 2, "total_steps": 4, "percent": 50},
            }],
        ) as read_jobs:
            self.assertEqual(
                self.client.get("/api/machine/active-jobs").status_code,
                401,
            )
            with self.client.session_transaction() as state:
                state["username"] = "alice"
            response = self.client.get("/api/machine/active-jobs")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["jobs"][0]["username"], "bob")
        self.assertEqual(set(response.json["jobs"][0]), {
            "label", "username", "status", "queued_at", "started_at", "progress",
        })
        read_jobs.assert_called_once()


class MachineOverviewTemplateTests(unittest.TestCase):
    def test_panel_escapes_username_and_keeps_personal_statistics(self):
        app = Flask(
            __name__,
            template_folder=str(Path(__file__).resolve().parents[1] / "web" / "templates"),
            static_folder=str(Path(__file__).resolve().parents[1] / "web" / "static"),
        )
        for endpoint in (
            "overview", "dashboard", "module_index", "job_history",
            "device_info", "admin_accounts", "change_password", "logout",
        ):
            app.add_url_rule("/{}".format(endpoint), endpoint=endpoint, view_func=lambda: "")
        from web.http.template_context import display_time

        app.jinja_env.filters["display_time"] = display_time

        with app.test_request_context("/overview"):
            from flask import render_template

            body = render_template(
                "overview.html",
                username="alice",
                csrf_token="token",
                modules=[],
                counts={
                    "queued": 1,
                    "running": 2,
                    "cancelling": 0,
                    "cancelled": 0,
                    "succeeded": 3,
                    "partial_success": 0,
                    "failed": 1,
                },
                total_count=7,
                machine_jobs=[{
                    "label": "分析任务",
                    "username": "<img src=x onerror=alert(1)>",
                    "status": "running",
                    "queued_at": "2026-12-01T10:00:00Z",
                    "started_at": "2026-12-01T10:01:00Z",
                    "progress": {"finished_steps": 1, "total_steps": 4, "percent": 25},
                }],
                queue_counts={"queued": 2, "running": 1, "cancelling": 0},
                recent_jobs=[],
                active_page="overview",
                analysis_modules=[],
                active_module_id=None,
                is_platform_admin=False,
                JOB_STATUS_LABELS={"running": "分析中"},
                submissions={"days": 14, "width": 560, "height": 150, "baseline": 128,
                            "label_y": 144, "bars": [], "total": 0, "peak": 0},
                distribution={"total": 7, "segments": [
                    {"status": "queued", "label": "排队中", "count": 1, "percent": 14, "x": 0, "width": 14.3},
                    {"status": "succeeded", "label": "已完成", "count": 3, "percent": 43, "x": 14.3, "width": 42.9},
                ]},
                stations=[{"id": "fastp", "label": "fastp", "note": "质量过滤", "running": 0}],
                host={"cpu": {"ok": False}, "memory": {"ok": False}, "disk": {"ok": False}},
            )

        self.assertIn("本机运行任务", body)
        self.assertIn("全局任务排队", body)
        self.assertIn("排队中", body)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", body)
        self.assertNotIn("<img src=x onerror=alert(1)>", body)
        self.assertIn("全部任务", body)
        self.assertIn(">7</strong>", body)


if __name__ == "__main__":
    unittest.main()
