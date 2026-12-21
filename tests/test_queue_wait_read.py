"""Unit tests for queue position and wait-reason read model."""

from __future__ import annotations

import unittest
from unittest import mock

from web.read_models.queue_wait_read import (
    WAIT_REASON_AHEAD,
    WAIT_REASON_CANCELLING_GATE,
    WAIT_REASON_SLOT_HELD,
    machine_queue_counts,
    queue_wait_for_job,
)


class _FakeResult:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class _FakeDb:
    def __init__(self, answers):
        self._answers = list(answers)
        self.statements = []

    def execute(self, query, params=None):
        self.statements.append((query, params))
        return _FakeResult(self._answers.pop(0))


def _connection(answers):
    db = _FakeDb(answers)

    class Ctx:
        def __enter__(self):
            return db

        def __exit__(self, *_args):
            return False

    return Ctx, db


class QueueWaitReadTests(unittest.TestCase):
    def test_machine_queue_counts(self):
        conn, _db = _connection([{"queued": 3, "running": 1, "cancelling": 2}])
        with mock.patch("web.read_models.queue_wait_read.execute", side_effect=lambda db, q, p=None: db.execute(q, p)):
            counts = machine_queue_counts(conn)
        self.assertEqual(counts, {"queued": 3, "running": 1, "cancelling": 2})

    def test_position_and_ahead_reason(self):
        row = {
            "id": "job-b",
            "status": "queued",
            "created_at": "2026-01-02T00:00:00Z",
        }
        answers = [
            {"ahead": 2},
            None,  # cancelling
            None,  # running
        ]
        conn, db = _connection(answers)

        def fake_execute(database, query, params=None):
            return database.execute(query, params)

        with mock.patch("web.read_models.queue_wait_read.execute", side_effect=fake_execute), mock.patch(
            "web.read_models.queue_wait_read.latest_resumed_for_job",
            return_value=None,
        ):
            payload = queue_wait_for_job(conn, row)
        self.assertEqual(payload["queue_position"], 3)
        self.assertEqual(payload["ahead_count"], 2)
        self.assertEqual(payload["wait_reason"], WAIT_REASON_AHEAD)
        self.assertIn("前方还有", payload["wait_reason_label"])

    def test_cancelling_gate_beats_ahead(self):
        row = {"id": "job-a", "status": "queued", "created_at": "2026-01-01T00:00:00Z"}
        answers = [
            {"ahead": 0},
            {"id": "cancel-1"},
            None,  # running
        ]
        conn, _db = _connection(answers)
        with mock.patch(
            "web.read_models.queue_wait_read.execute",
            side_effect=lambda db, q, p=None: db.execute(q, p),
        ), mock.patch(
            "web.read_models.queue_wait_read.latest_resumed_for_job",
            return_value=None,
        ):
            payload = queue_wait_for_job(conn, row)
        self.assertEqual(payload["wait_reason"], WAIT_REASON_CANCELLING_GATE)

    def test_slot_held_includes_elapsed(self):
        row = {"id": "job-a", "status": "queued", "created_at": "2026-01-01T00:00:00Z"}
        answers = [
            {"ahead": 0},
            None,  # cancelling
            {
                "id": "run-1",
                "started_at": "2026-01-01T00:00:00+00:00",
                "completed_at": None,
            },
        ]
        conn, _db = _connection(answers)
        with mock.patch(
            "web.read_models.queue_wait_read.execute",
            side_effect=lambda db, q, p=None: db.execute(q, p),
        ), mock.patch(
            "web.read_models.queue_wait_read.elapsed_seconds",
            return_value=125,
        ), mock.patch(
            "web.read_models.queue_wait_read.latest_resumed_for_job",
            return_value=None,
        ):
            payload = queue_wait_for_job(conn, row)
        self.assertEqual(payload["wait_reason"], WAIT_REASON_SLOT_HELD)
        self.assertEqual(payload["slot_elapsed_seconds"], 125)
        self.assertEqual(payload["slot_elapsed_label"], "2分 5秒")

    def test_non_queued_has_no_position(self):
        row = {"id": "job-a", "status": "running", "created_at": "2026-01-01T00:00:00Z"}
        conn, _db = _connection([])
        with mock.patch(
            "web.read_models.queue_wait_read.execute",
            side_effect=lambda db, q, p=None: db.execute(q, p),
        ), mock.patch(
            "web.read_models.queue_wait_read.latest_resumed_for_job",
            return_value=None,
        ):
            payload = queue_wait_for_job(conn, row)
        self.assertIsNone(payload["queue_position"])
        self.assertIsNone(payload["wait_reason"])


if __name__ == "__main__":
    unittest.main()
