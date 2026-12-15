"""Task lifecycle: transitions, idempotency, lease, outbox, integrity."""

from __future__ import annotations

import unittest
from unittest import mock

from web.tasks import task_lifecycle


class TransitionRulesTests(unittest.TestCase):
    def test_job_illegal_transition_rejected(self):
        with self.assertRaises(task_lifecycle.LifecycleError):
            task_lifecycle.assert_job_transition("succeeded", "running")

    def test_step_running_to_queued_allowed_for_resume(self):
        task_lifecycle.assert_step_transition("running", "queued")

    def test_result_integrity_blocks_success_with_open_steps(self):
        with self.assertRaises(task_lifecycle.LifecycleError):
            task_lifecycle.assert_job_terminal_integrity(
                status="succeeded", open_step_count=1
            )

    def test_idempotency_key_validation(self):
        self.assertEqual(
            task_lifecycle.validate_idempotency_key("abc-12345"),
            "abc-12345",
        )
        with self.assertRaises(task_lifecycle.LifecycleError):
            task_lifecycle.validate_idempotency_key("bad key")


class CompensateKeepsRecoverableTests(unittest.TestCase):
    def test_compensate_failed_enqueue_does_not_finish_failed(self):
        from web.tasks import task_scheduler
        from web.tasks import work_item_delivery

        with mock.patch.object(task_scheduler, "finish_job") as finish:
            with mock.patch.object(work_item_delivery, "connection") as conn_factory:
                conn = mock.MagicMock()
                cur = mock.MagicMock()
                conn_factory.return_value.__enter__.return_value = conn
                conn.cursor.return_value.__enter__.return_value = cur
                cur.fetchone.side_effect = [
                    {"status": "queued"},
                    {"id": "step-1", "worker_type": "qc", "status": "pending"},
                ]
                with mock.patch.object(work_item_delivery, "mark_deliverable_on_cursor"):
                    with mock.patch.object(
                        work_item_delivery.task_lifecycle, "enqueue_outbox"
                    ):
                        work_item_delivery.compensate_failed_enqueue("job-1")
        finish.assert_not_called()


class CancelInvalidatesRqTests(unittest.TestCase):
    def test_invalidate_step_deliveries_helper_exists(self):
        from web.infra import rq_adapter

        self.assertTrue(callable(rq_adapter.invalidate_step_deliveries))


if __name__ == "__main__":
    unittest.main()


class MissingTableTests(unittest.TestCase):
    """A missing lifecycle table is a broken deployment: surface it, never skip."""

    def test_missing_tables_raise_instead_of_silently_skipping(self):
        from psycopg import errors as pg_errors
        from unittest import mock

        from web.tasks import task_lifecycle

        cur = mock.Mock()
        cur.execute.side_effect = pg_errors.UndefinedTable("relation missing")
        calls = (
            lambda: task_lifecycle.record_transition(
                cur,
                subject_type="job",
                subject_id="j",
                job_id="j",
                from_status=None,
                to_status="queued",
                actor="user:alice",
            ),
            lambda: task_lifecycle.mark_outbox_delivered(cur, "s"),
            lambda: task_lifecycle.list_undelivered_outbox(cur),
            lambda: task_lifecycle.find_fresh_idempotent_job(
                cur, owner="alice", idempotency_key="k"
            ),
            lambda: task_lifecycle.store_idempotency_key(
                cur, owner="alice", idempotency_key="k", job_id="j"
            ),
        )
        for call in calls:
            with self.assertRaises(pg_errors.UndefinedTable):
                call()
