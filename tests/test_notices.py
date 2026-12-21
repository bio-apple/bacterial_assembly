"""Unit tests for the lab notices module interface."""

from __future__ import annotations

import unittest
from unittest import mock

from web.accounts.notices import (
    latest_resumed_for_job,
    list_owner_notices,
    list_recent_resumed,
    mark_owner_notices_read,
    unread_count,
)


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows if isinstance(rows, list) else [rows]

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class NoticesInterfaceTests(unittest.TestCase):
    def test_list_owner_notices_limits_and_orders(self):
        captured = []

        def fake_execute(_db, sql, params=None):
            captured.append((sql, params))
            return _FakeResult(
                [
                    {
                        "id": 2,
                        "job_id": "j1",
                        "kind": "submitted",
                        "message": "S 已提交",
                        "created_at": "t",
                        "read_at": None,
                    }
                ]
            )

        with mock.patch("web.accounts.notices.execute", side_effect=fake_execute):
            rows = list_owner_notices(object(), "alice")
        self.assertEqual(rows[0]["id"], 2)
        sql, params = captured[0]
        self.assertIn("FROM notices", sql)
        self.assertIn("ORDER BY id DESC", sql)
        self.assertIn("LIMIT %s", sql)
        self.assertEqual(params, ("alice", 40))

    def test_unread_count_and_mark_read_are_owner_scoped(self):
        captured = []

        def fake_execute(_db, sql, params=None):
            captured.append((sql, params))
            if "COUNT(*)" in sql:
                return _FakeResult({"unread": 3})
            return _FakeResult([])

        with mock.patch("web.accounts.notices.execute", side_effect=fake_execute):
            self.assertEqual(unread_count(object(), "alice"), 3)
            mark_owner_notices_read(object(), "alice")
        self.assertEqual(captured[0][1], ("alice",))
        self.assertIn("read_at IS NULL", captured[0][0])
        self.assertIn("UPDATE notices SET read_at = NOW()", captured[1][0])
        self.assertEqual(captured[1][1], ("alice",))

    def test_recent_resumed_exposes_owner_as_username(self):
        captured = []

        def fake_execute(_db, sql, params=None):
            captured.append((sql, params))
            return _FakeResult(
                [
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
            )

        with mock.patch("web.accounts.notices.execute", side_effect=fake_execute):
            rows = list_recent_resumed(object(), limit=10)
        self.assertEqual(rows[0]["username"], "lab")
        sql, params = captured[0]
        self.assertIn("n.owner AS username", sql)
        self.assertIn("kind = 'resumed'", sql)
        self.assertEqual(params, (10,))

    def test_latest_resumed_for_job_filters_kind(self):
        captured = []

        def fake_execute(_db, sql, params=None):
            captured.append((sql, params))
            return _FakeResult({"id": 4, "message": "已恢复", "created_at": "t"})

        with mock.patch("web.accounts.notices.execute", side_effect=fake_execute):
            row = latest_resumed_for_job(object(), "job-a")
        self.assertEqual(row["id"], 4)
        sql, params = captured[0]
        self.assertIn("kind = 'resumed'", sql)
        self.assertEqual(params, ("job-a",))


if __name__ == "__main__":
    unittest.main()
