"""查看者 module: roles, job visibility, rerun, 改密门禁 (no PostgreSQL)."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from unittest import mock

from werkzeug.security import generate_password_hash

from web.viewer import (
    AccountState,
    MemoryDirectory,
    Viewer,
    ROLE_ADMIN,
    ROLE_USER,
    default_directory,
    is_builtin_admin,
)


def viewer(username, *, role=ROLE_USER, enabled=True, must_change=False) -> Viewer:
    return Viewer(
        username=username, role=role, enabled=enabled, must_change_password=must_change
    )


class ViewerRuleTests(unittest.TestCase):
    def test_job_scope_for_user_ignores_owner_filter(self):
        self.assertEqual(viewer("alice").job_scope(), ("owner = %s", ["alice"]))
        self.assertEqual(
            viewer("alice").job_scope("bob"), ("owner = %s", ["alice"])
        )

    def test_job_scope_for_admin_sees_all_or_one_owner(self):
        admin = viewer("ops", role=ROLE_ADMIN)
        self.assertEqual(admin.job_scope(), ("TRUE", []))
        self.assertEqual(admin.job_scope("bob"), ("owner = %s", ["bob"]))

    def test_disabled_admin_loses_admin_but_builtin_never_does(self):
        self.assertFalse(viewer("ops", role=ROLE_ADMIN, enabled=False).is_admin)
        self.assertTrue(viewer("admin", enabled=False).is_admin)
        self.assertTrue(is_builtin_admin("admin"))

    def test_can_open_is_owner_or_admin(self):
        job = {"owner": "bob"}
        self.assertTrue(viewer("bob").can_open(job))
        self.assertFalse(viewer("alice").can_open(job))
        self.assertTrue(viewer("ops", role=ROLE_ADMIN).can_open(job))

    def test_cancel_allows_admin_or_owner_for_queued_running(self):
        queued = {"owner": "alice", "status": "queued"}
        self.assertTrue(viewer("alice").can_cancel(queued))
        self.assertFalse(viewer("bob").can_cancel(queued))
        self.assertTrue(viewer("ops", role=ROLE_ADMIN).can_cancel(queued))
        self.assertFalse(viewer("alice").can_cancel({"owner": "alice", "status": "succeeded"}))

    def test_rerun_is_owner_only_even_for_admin(self):
        row = {"owner": "alice", "input_r1": "/a", "input_r2": "/b"}
        with mock.patch("web.job_artifacts.inputs_ready", return_value=True):
            self.assertTrue(viewer("alice").can_rerun(row))
            self.assertFalse(viewer("admin", role=ROLE_ADMIN).can_rerun(row))
            self.assertFalse(viewer("bob").can_rerun(row))
        with mock.patch("web.job_artifacts.inputs_ready", return_value=False):
            self.assertFalse(viewer("alice").can_rerun(row))

    def test_gate_allows_everything_without_pending_change(self):
        self.assertEqual(viewer("alice").gate("overview", False), "allow")

    def test_gate_limits_to_password_change_and_logout(self):
        pending = viewer("alice", must_change=True)
        self.assertEqual(pending.gate("change_password", False), "allow")
        self.assertEqual(pending.gate("logout", False), "allow")
        self.assertEqual(pending.gate("overview", False), "redirect")
        self.assertEqual(pending.gate("create_job", True), "api_forbid")


class DirectoryTests(unittest.TestCase):
    def test_memory_directory_only_builtin_admin_is_admin(self):
        directory = MemoryDirectory({"admin": "h", "ops": "h"})
        self.assertEqual(
            directory.lookup("admin"),
            AccountState(enabled=True, role=ROLE_ADMIN, must_change_password=False),
        )
        self.assertEqual(directory.lookup("ops").role, ROLE_USER)
        self.assertIsNone(directory.lookup("ghost"))

    def test_default_directory_follows_database_url(self):
        from web.viewer import PostgresDirectory

        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}):
            self.assertIsInstance(default_directory({"a": "h"}), MemoryDirectory)
        with mock.patch.dict(os.environ, {"DATABASE_URL": "postgresql://x/y"}):
            self.assertIsInstance(default_directory(), PostgresDirectory)


class ViewerThroughAppTests(unittest.TestCase):
    """The memory adapter drives sessions end to end with no database."""

    def setUp(self):
        # create_app points tempfile.tempdir at DATA_ROOT; undo that afterwards.
        self.addCleanup(setattr, tempfile, "tempdir", tempfile.tempdir)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(
            os.environ,
            {"DATABASE_URL": "", "ASSEMBLY_WEB_AUTOCREATE": "0"},
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        from web.app import create_app

        password_hash = generate_password_hash("pw-pw-pw-1")
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "x" * 32,
                "DATA_ROOT": self.tmp,
                "USERS": {"admin": password_hash, "alice": password_hash},
            }
        )

    def test_viewer_is_resolved_once_per_request(self):
        directory = self.app.extensions["viewer_directory"]
        with self.app.test_request_context("/"):
            from flask import session

            from web.viewer import current_viewer

            session["username"] = "alice"
            with mock.patch.object(
                directory, "lookup", wraps=directory.lookup
            ) as lookup:
                for _ in range(3):
                    self.assertFalse(current_viewer().is_admin)
                self.assertEqual(lookup.call_count, 1)

    def test_unknown_account_is_not_enabled(self):
        with self.app.test_request_context("/"):
            from flask import session

            from web.viewer import current_viewer

            session["username"] = "ghost"
            self.assertFalse(current_viewer().enabled)

    def test_only_builtin_admin_sees_account_management(self):
        client = self.app.test_client()
        with client.session_transaction() as sess:
            sess["username"] = "alice"
            sess["csrf_token"] = "t"
        page = client.get("/account/password").get_data(as_text=True)
        self.assertNotIn(">用户管理</span>", page)
        with client.session_transaction() as sess:
            sess["username"] = "admin"
        page = client.get("/account/password").get_data(as_text=True)
        self.assertIn(">用户管理</span>", page)


if __name__ == "__main__":
    unittest.main()
