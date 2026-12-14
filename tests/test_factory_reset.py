"""Factory reset boundaries, confirmation, and failure handling."""

import tempfile
import unittest
from functools import wraps
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from flask import Blueprint, Flask, abort, request, session

from web.factory_reset import USER_DATA_DIRECTORIES, FactoryResetBlocked, reset_user_data
from web.routes.accounts import register_routes


class FakeCursor:
    def __init__(self, active_jobs=()):
        self.active_jobs = list(active_jobs)
        self.rows = []
        self.rowcount = 0
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params=()):
        self.statements.append((query, params))
        if query.startswith("SELECT id, owner FROM jobs"):
            self.rows = list(self.active_jobs)
        else:
            self.rows = []
            self.rowcount = 1

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class FakeConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return self.fake_cursor


class FactoryResetTests(unittest.TestCase):
    def test_removes_user_data_but_preserves_database_and_other_root_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for relative in USER_DATA_DIRECTORIES:
                directory = root / relative / "user-data"
                directory.mkdir(parents=True)
                (directory / "sample.fastq").write_text("data", encoding="utf-8")
            unmanaged = root / "unmanaged"
            unmanaged.mkdir()
            (unmanaged / "keep.txt").write_text("keep", encoding="utf-8")
            (root / "deployment.env").write_text("keep", encoding="utf-8")

            cursor = FakeCursor()
            with (
                mock.patch("web.user_data_removal.connection", return_value=FakeConnection(cursor)),
                mock.patch("web.factory_reset.connection", return_value=FakeConnection(cursor)),
            ):
                reset_user_data(root)

            for relative in USER_DATA_DIRECTORIES:
                self.assertEqual(list((root / relative).iterdir()), [])
            self.assertEqual((unmanaged / "keep.txt").read_text(encoding="utf-8"), "keep")
            self.assertEqual((root / "deployment.env").read_text(encoding="utf-8"), "keep")
            deletes = [(query, params) for query, params in cursor.statements if query.startswith("DELETE")]
            self.assertEqual(
                [query.split()[2] for query, _params in deletes],
                ["notices", "jobs", "uploads", "sequencing_batches", "samples", "users"],
            )
            self.assertEqual(deletes[-1][1], ("admin",))

    def test_running_job_that_cannot_stop_blocks_reset_before_deletion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "jobs" / "active" / "output"
            target.mkdir(parents=True)
            marker = target / "keep.txt"
            marker.write_text("keep", encoding="utf-8")
            cursor = FakeCursor([{"id": "job-id", "owner": "alice"}])
            outcome = SimpleNamespace(stopped=False)
            with (
                mock.patch("web.user_data_removal.connection", return_value=FakeConnection(cursor)),
                mock.patch("web.factory_reset.connection", return_value=FakeConnection(cursor)),
                mock.patch("web.task_cancel.request_cancel", return_value=outcome),
            ):
                with self.assertRaises(FactoryResetBlocked):
                    reset_user_data(root)
            self.assertTrue(marker.is_file())
            self.assertFalse(any(query.startswith("DELETE") for query, _ in cursor.statements))

    def test_refuses_symlinked_storage_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            outside = Path(tmp) / "outside"
            root.mkdir()
            outside.mkdir()
            marker = outside / "keep.txt"
            marker.write_text("keep", encoding="utf-8")
            (root / "jobs").symlink_to(outside, target_is_directory=True)
            with mock.patch("web.factory_reset.connection") as database:
                with self.assertRaises(OSError):
                    reset_user_data(root)
            database.assert_not_called()
            self.assertTrue(marker.is_file())


class FactoryResetRouteTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(SECRET_KEY="test-secret", DATA_ROOT=Path("/tmp/reset-test"))

        def login_required(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                if not session.get("username"):
                    abort(401)
                return view(*args, **kwargs)

            return wrapped

        def require_csrf():
            supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
            if supplied != session.get("csrf_token") or not supplied:
                abort(400)

        hooks = SimpleNamespace(
            login_required=login_required,
            require_csrf=require_csrf,
            csrf_token=lambda: "test-csrf",
            connection=lambda: None,
        )
        blueprint = Blueprint("account_routes", __name__)
        register_routes(blueprint, hooks)
        app.register_blueprint(blueprint)
        app.add_url_rule("/device", endpoint="device_info", view_func=lambda: "device")
        self.client = app.test_client()

    def test_requires_platform_admin_csrf_and_exact_confirmation(self):
        with self.client.session_transaction() as state:
            state["username"] = "alice"
            state["csrf_token"] = "test-csrf"
        denied = self.client.post(
            "/admin/factory-reset",
            data={"csrf_token": "test-csrf", "confirmation": "恢复出厂设置"},
        )
        self.assertEqual(denied.status_code, 404)

        with self.client.session_transaction() as state:
            state["username"] = "admin"
        bad_csrf = self.client.post(
            "/admin/factory-reset",
            data={"confirmation": "恢复出厂设置"},
        )
        self.assertEqual(bad_csrf.status_code, 400)

        with self.client.session_transaction() as state:
            state["csrf_token"] = "test-csrf"
        with mock.patch("web.routes.accounts.reset_user_data") as reset:
            bad_phrase = self.client.post(
                "/admin/factory-reset",
                data={"csrf_token": "test-csrf", "confirmation": "删除"},
            )
            self.assertEqual(bad_phrase.status_code, 302)
            reset.assert_not_called()

            accepted = self.client.post(
                "/admin/factory-reset",
                data={"csrf_token": "test-csrf", "confirmation": "恢复出厂设置"},
            )
        self.assertEqual(accepted.status_code, 302)
        reset.assert_called_once_with(Path("/tmp/reset-test"))


if __name__ == "__main__":
    unittest.main()
