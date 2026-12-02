"""任务归属 module tests (PostgreSQL when DATABASE_URL is set)."""

from __future__ import annotations

import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from werkzeug.security import generate_password_hash


class OwnershipScopeUnitTests(unittest.TestCase):
    def test_jobs_owner_clause_non_admin(self):
        from web.ownership import jobs_owner_clause

        sql, params = jobs_owner_clause("alice")
        self.assertEqual(sql, "owner = %s")
        self.assertEqual(params, ["alice"])
        sql2, params2 = jobs_owner_clause("alice", owner_filter="bob")
        self.assertEqual(sql2, "owner = %s")
        self.assertEqual(params2, ["alice"])

    def test_jobs_owner_clause_admin(self):
        from web.ownership import jobs_owner_clause

        sql, params = jobs_owner_clause("admin")
        self.assertEqual(sql, "TRUE")
        self.assertEqual(params, [])
        sql2, params2 = jobs_owner_clause("admin", owner_filter="bob")
        self.assertEqual(sql2, "owner = %s")
        self.assertEqual(params2, ["bob"])

    def test_can_rerun_job(self):
        from web.ownership import can_rerun_job

        row = {"owner": "alice", "input_r1": "/a", "input_r2": "/b"}
        with mock.patch("web.job_artifacts.inputs_ready", return_value=True):
            self.assertTrue(can_rerun_job(row, "alice"))
            self.assertFalse(can_rerun_job(row, "admin"))
            self.assertFalse(can_rerun_job(row, "bob"))
        with mock.patch("web.job_artifacts.inputs_ready", return_value=False):
            self.assertFalse(can_rerun_job(row, "alice"))


@unittest.skipUnless(
    os.environ.get("DATABASE_URL", "").strip(),
    "DATABASE_URL required",
)
class OwnershipPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from web.migrate_pg import apply_migrations
        from web.pg import close_pool

        close_pool()
        apply_migrations()

    def setUp(self):
        self._tempdir = tempfile.tempdir
        self.root = Path(tempfile.mkdtemp(prefix="ba-own-"))
        secret = "x" * 32
        users = {"alice": generate_password_hash("pw", method="scrypt")}
        os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:56379/0")
        from web.users_store import upsert_users

        upsert_users(users)
        from web.app import create_app

        self.app = create_app(
            {
                "SECRET_KEY": secret,
                "TESTING": True,
                "USERS": users,
                "DATA_ROOT": str(self.root),
                "SESSION_COOKIE_SECURE": False,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        import shutil

        from web.pg import connection

        tempfile.tempdir = self._tempdir
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM users WHERE username = %s", ("alice",))
                job_id = getattr(self, "job_id", None)
                if job_id:
                    cur.execute("DELETE FROM jobs WHERE id = %s", (job_id,))
        shutil.rmtree(self.root, ignore_errors=True)

    def test_owned_job_404_for_other_owner(self):
        from web.pg import connection, execute

        self.job_id = job_id = str(uuid.uuid4())
        with connection() as db:
            execute(
                db,
                """
                INSERT INTO jobs (
                    id, owner, status, assemblers, threads, sample,
                    input_r1, input_r2, output_dir, log_path
                ) VALUES (
                    %s, 'bob', 'queued', %s, 1, 's',
                    '/r1', '/r2', '/out', '/log'
                )
                """,
                (job_id, '["spades"]'),
            )
        with self.app.test_request_context():
            from flask import session

            session["username"] = "alice"
            from werkzeug.exceptions import NotFound
            from web.ownership import owned_job

            with self.assertRaises(NotFound):
                owned_job(job_id)

    def test_history_empty_for_owner(self):
        # login
        with self.client.session_transaction() as sess:
            sess["username"] = "alice"
            sess["csrf_token"] = "tok"
        response = self.client.get("/history")
        self.assertEqual(response.status_code, 200)
        self.assertIn("还没有任务".encode("utf-8"), response.data)


if __name__ == "__main__":
    unittest.main()
