import unittest
from unittest import mock


class AnalysisTaskSchedulerTests(unittest.TestCase):
    def test_activates_oldest_queued_task(self):
        from web import task_scheduler

        with mock.patch.object(task_scheduler, "connection") as connection:
            cur = mock.MagicMock()
            cur.fetchone.side_effect = [
                None,
                {"id": "job-oldest"},
                {"id": "step-first", "worker_type": "qc", "status": "pending"},
            ]
            cur.fetchall.return_value = []
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
            with mock.patch.object(task_scheduler, "enqueue_step") as enqueue:
                active = task_scheduler.start_next_queued_job()

        self.assertEqual(active, "job-oldest")
        enqueue.assert_called_once_with("step-first", "qc")
        selection = next(
            call.args[0]
            for call in cur.execute.call_args_list
            if "FROM jobs" in call.args[0] and "status = 'queued'" in call.args[0]
        )
        self.assertIn("ORDER BY created_at, id", selection)

    def test_redelivers_queued_steps_for_active_task(self):
        from web import task_scheduler

        with mock.patch.object(task_scheduler, "connection") as connection:
            cur = mock.MagicMock()
            cur.fetchone.return_value = None
            cur.fetchall.side_effect = [
                [{"id": "active-job"}],
                [{"id": "step-queued", "worker_type": "assembly"}],
            ]
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
            with mock.patch.object(task_scheduler, "enqueue_step") as enqueue:
                active = task_scheduler.start_next_queued_job()

        self.assertIsNone(active)
        enqueue.assert_called_once_with("step-queued", "assembly")

    def test_does_not_activate_when_task_is_already_running_without_queued_steps(self):
        from web import task_scheduler

        with mock.patch.object(task_scheduler, "connection") as connection:
            cur = mock.MagicMock()
            cur.fetchone.return_value = None
            cur.fetchall.side_effect = [[{"id": "active-job"}], []]
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
            with mock.patch.object(task_scheduler, "enqueue_step") as enqueue:
                active = task_scheduler.start_next_queued_job()

        self.assertIsNone(active)
        enqueue.assert_not_called()

    def test_cancellation_in_progress_blocks_next_task(self):
        from web import task_scheduler

        with mock.patch.object(task_scheduler, "connection") as connection:
            cur = mock.MagicMock()
            cur.fetchone.return_value = {"id": "cancelling-job"}
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
            with mock.patch.object(task_scheduler, "enqueue_step") as enqueue:
                active = task_scheduler.start_next_queued_job()

        self.assertIsNone(active)
        enqueue.assert_not_called()

    def test_finish_job_writes_terminal_status_then_releases_slot(self):
        from web import task_scheduler

        with mock.patch.object(task_scheduler, "connection") as connection:
            cur = mock.MagicMock()
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
            with mock.patch.object(task_scheduler, "release_run_slot") as release:
                task_scheduler.finish_job(
                    "job-1", status="failed", error="boom", skip_open_steps=True
                )
        release.assert_called_once_with()
        sql = " ".join(call.args[0] for call in cur.execute.call_args_list)
        self.assertIn("status = %s", sql)
        self.assertIn("status = 'skipped'", sql)


class QueuedStepClaimTests(unittest.TestCase):
    def test_queued_task_cannot_claim_before_admission(self):
        from web.step_store import claim_step

        with mock.patch("web.step_store.connection") as connection:
            cur = mock.MagicMock()
            cur.fetchone.side_effect = [
                {
                    "id": "step-oldest",
                    "job_id": "job-oldest",
                    "step_name": "validatefastq",
                    "status": "queued",
                    "attempt": 0,
                    "max_attempts": 3,
                    "error": None,
                },
                {"status": "queued", "cancel_requested": False},
            ]
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur

            claimed = claim_step("step-oldest", "worker")

        self.assertIsNone(claimed)
        self.assertFalse(
            any(
                "SET status = 'running'" in call.args[0]
                for call in cur.execute.call_args_list
            )
        )

    def test_running_task_can_claim_step(self):
        from web.step_store import claim_step

        step = {
            "id": "step-oldest",
            "job_id": "job-oldest",
            "step_name": "validatefastq",
            "status": "queued",
            "attempt": 0,
            "max_attempts": 3,
            "error": None,
        }
        with mock.patch("web.step_store.connection") as connection:
            cur = mock.MagicMock()
            cur.fetchone.side_effect = [
                step,
                {"status": "running", "cancel_requested": False},
                step,
            ]
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur

            claimed = claim_step("step-oldest", "worker")

        self.assertEqual(claimed, step)

    def test_terminal_task_cannot_claim_a_late_retry(self):
        from web.step_store import claim_step

        with mock.patch("web.step_store.connection") as connection:
            cur = mock.MagicMock()
            cur.fetchone.side_effect = [
                {
                    "id": "step-failed",
                    "job_id": "job-failed",
                    "step_name": "spades",
                    "status": "failed",
                    "attempt": 1,
                    "max_attempts": 3,
                    "error": "Docker Engine is unavailable",
                },
                {"status": "failed", "cancel_requested": False},
            ]
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur

            claimed = claim_step("step-failed", "worker")

        self.assertIsNone(claimed)


class StaleReclaimTests(unittest.TestCase):
    def test_reclaim_feeds_task_level_failure(self):
        from web import rq_jobs

        with mock.patch.object(
            rq_jobs, "reclaim_stale_running_steps", return_value=["step-stale"]
        ):
            with mock.patch.object(rq_jobs, "on_step_finished") as finished:
                rq_jobs._reclaim_stale_into_task_flow()
        finished.assert_called_once_with("step-stale", "failed")


if __name__ == "__main__":
    unittest.main()
