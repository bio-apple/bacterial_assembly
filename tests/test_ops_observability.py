"""Operational metrics counters, read model, and admin API."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from web.infra.ops_counters import bump, reset_for_tests, set_process_role, snapshot
from web.infra.ops_log import format_ops_fields
from web.read_models.ops_read import build_ops_metrics, list_cancelling_jobs, list_recent_resumed


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows if isinstance(rows, list) else [rows]

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class _FakeDb:
    def __init__(self, answers):
        self._answers = list(answers)

    def execute(self, query, params=None):
        return _FakeResult(self._answers.pop(0))


def _connection(answers):
    db = _FakeDb(answers)

    class Ctx:
        def __enter__(self):
            return db

        def __exit__(self, *_args):
            return False

    return Ctx


class OpsCountersTests(unittest.TestCase):
    def setUp(self):
        reset_for_tests()
        set_process_role("web")

    def test_bump_and_snapshot(self):
        bump("docker_stop_failures")
        bump("lease_reclaims", 3)
        bump("unknown_key")
        self.assertEqual(
            snapshot(),
            {
                "recovery_runs": 0,
                "compensate_enqueue": 0,
                "lease_reclaims": 3,
                "docker_stop_failures": 1,
            },
        )

    def test_format_ops_fields_order(self):
        text = format_ops_fields(
            reason="admit",
            job_id="j1",
            admission="admitted",
            step_id="s1",
        )
        self.assertEqual(
            text,
            "job_id=j1 step_id=s1 admission=admitted reason=admit",
        )


class OpsReadTests(unittest.TestCase):
    def setUp(self):
        reset_for_tests()
        set_process_role("web")

    def test_list_cancelling_and_resumed(self):
        cancelling = [
            {
                "id": "j-cancel",
                "owner": "admin",
                "sample": "S1",
                "status": "cancelling",
                "error": "取消未完成：x",
                "created_at": "t0",
                "updated_at": "t1",
                "started_at": None,
            }
        ]
        resumed = [
            {
                "notice_id": 9,
                "job_id": "j-resume",
                "message": "已恢复",
                "created_at": "t2",
                "username": "lab",
                "sample": "S2",
                "job_status": "running",
                "owner": "lab",
            }
        ]
        queries = []

        def run(db, query, params=None):
            queries.append(query)
            return db.execute(query, params)

        with mock.patch("web.read_models.ops_read.execute", side_effect=run), mock.patch(
            "web.accounts.notices.execute", side_effect=run
        ):
            jobs = list_cancelling_jobs(_connection([cancelling]))
            notices = list_recent_resumed(_connection([resumed]))
        self.assertEqual(jobs[0]["id"], "j-cancel")
        self.assertEqual(jobs[0]["status_label"], "取消中")
        self.assertEqual(notices[0]["notice_id"], 9)
        self.assertEqual(notices[0]["username"], "lab")
        self.assertEqual(notices[0]["job_status_label"], "分析中")
        resumed_sql = queries[-1]
        self.assertIn("n.owner AS username", resumed_sql)
        self.assertNotIn("n.username", resumed_sql)

    def test_build_ops_metrics_shape(self):
        bump("recovery_runs")
        answers = [
            {"queued": 2, "running": 1, "cancelling": 1},
            [{"status": "queued", "n": 2}, {"status": "running", "n": 1}],
            [],
        ]
        with mock.patch(
            "web.read_models.ops_read.execute",
            side_effect=lambda db, q, p=None: db.execute(q, p),
        ), mock.patch(
            "web.read_models.ops_read.list_recent_resumed_rows",
            return_value=[],
        ):
            payload = build_ops_metrics(_connection(answers))
        self.assertEqual(payload["process"]["role"], "web")
        self.assertEqual(payload["queue"]["queued"], 2)
        self.assertEqual(payload["counters"]["recovery_runs"], 1)
        self.assertIn("job_status_counts", payload)


class AdminMetricsApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("ASSEMBLY_WEB_AUTOCREATE", "0")
        cls._prior_tempdir = tempfile.tempdir
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="ba-ops-metrics-")
        root = Path(cls._tmpdir.name)
        from web.app import create_app

        cls.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "x" * 32,
                "DATA_ROOT": str(root / "data"),
                "USERS_FILE": str(root / "users.json"),
                "USERS": {"admin": "hash", "lab": "hash"},
            }
        )
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        tempfile.tempdir = cls._prior_tempdir
        cls._tmpdir.cleanup()

    def _login(self, username: str):
        with self.client.session_transaction() as sess:
            sess["username"] = username
            sess["csrf_token"] = "test-csrf"

    def test_metrics_admin_ok_user_hidden(self):
        self._login("lab")
        denied = self.client.get("/api/admin/metrics")
        self.assertEqual(denied.status_code, 404)

        self._login("admin")
        with mock.patch(
            "web.http.routes.api.ops.build_ops_metrics",
            return_value={
                "process": {"role": "web", "pid": 1},
                "queue": {"queued": 0, "running": 0, "cancelling": 0},
                "job_status_counts": {},
                "counters": snapshot(),
                "cancelling_jobs": [],
                "recent_resumed": [],
            },
        ):
            ok = self.client.get("/api/admin/metrics")
        self.assertEqual(ok.status_code, 200)
        body = ok.get_json()
        self.assertEqual(body["process"]["role"], "web")
        self.assertIn("meta", body)


if __name__ == "__main__":
    unittest.main()
