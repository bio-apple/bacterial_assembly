import unittest
from unittest import mock


class AnalysisTaskSchedulerTests(unittest.TestCase):
    def test_activates_oldest_queued_task(self):
        from web.tasks import task_scheduler

        with mock.patch.object(task_scheduler, "connection") as connection:
            cur = mock.MagicMock()
            # admit_next: cancelling check None, running check None, oldest job, first step
            cur.fetchone.side_effect = [
                None,
                None,
                {"id": "job-oldest"},
                {"id": "step-first", "worker_type": "qc", "status": "pending"},
            ]
            cur.fetchall.return_value = []
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
            with mock.patch(
                "web.tasks.work_item_delivery.deliver_admitted_steps"
            ) as deliver:
                with mock.patch.object(task_scheduler, "mark_deliverable_on_cursor"):
                    with mock.patch.object(task_scheduler.task_lifecycle, "transition_job"):
                        active = task_scheduler.admit_next_queued_job()

        self.assertEqual(active, "job-oldest")
        deliver.assert_called_once()
        args, kwargs = deliver.call_args
        self.assertEqual(args[0][0]["id"], "step-first")
        self.assertEqual(kwargs.get("admitted_job_id"), "job-oldest")
        selection = next(
            call.args[0]
            for call in cur.execute.call_args_list
            if "FROM jobs" in call.args[0] and "status = 'queued'" in call.args[0]
        )
        self.assertIn("ORDER BY created_at, id", selection)

    def test_redelivers_queued_steps_for_active_task(self):
        from web.tasks import work_item_delivery

        with mock.patch.object(
            work_item_delivery.task_lifecycle, "reclaim_expired_leases", return_value=[]
        ):
            with mock.patch.object(work_item_delivery, "pump", return_value=0):
                with mock.patch.object(work_item_delivery, "connection") as connection:
                    cur = mock.MagicMock()
                    cur.fetchone.return_value = None
                    cur.fetchall.side_effect = [
                        [{"id": "active-job"}],
                        [{"id": "step-queued", "worker_type": "assembly"}],
                    ]
                    connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
                    with mock.patch.object(work_item_delivery, "deliver_step") as enqueue:
                        work_item_delivery.ensure_active_deliveries()

        enqueue.assert_called_once_with("step-queued", "assembly")

    def test_admit_skips_when_task_is_already_running(self):
        from web.tasks import task_scheduler

        with mock.patch.object(task_scheduler, "connection") as connection:
            cur = mock.MagicMock()
            cur.fetchone.side_effect = [None, {"id": "active-job"}]
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
            with mock.patch(
                "web.tasks.work_item_delivery.deliver_admitted_steps"
            ) as deliver:
                active = task_scheduler.admit_next_queued_job()

        self.assertIsNone(active)
        deliver.assert_not_called()

    def test_cancellation_in_progress_blocks_next_task(self):
        from web.tasks import task_scheduler

        with mock.patch.object(task_scheduler, "connection") as connection:
            cur = mock.MagicMock()
            cur.fetchone.return_value = {"id": "cancelling-job"}
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
            with mock.patch(
                "web.tasks.work_item_delivery.deliver_admitted_steps"
            ) as deliver:
                active = task_scheduler.admit_next_queued_job()

        self.assertIsNone(active)
        deliver.assert_not_called()

    def test_release_run_slot_ensures_then_admits(self):
        from web.tasks import task_scheduler

        with mock.patch(
            "web.tasks.work_item_delivery.ensure_active_deliveries"
        ) as ensure:
            with mock.patch.object(
                task_scheduler, "admit_next_queued_job", return_value="job-2"
            ) as admit:
                active = task_scheduler.release_run_slot()
        ensure.assert_called_once_with()
        admit.assert_called_once_with(raise_for_job_id=None)
        self.assertEqual(active, "job-2")

    def test_finish_job_writes_terminal_status_then_releases_slot(self):
        from web.tasks import task_scheduler

        with mock.patch.object(task_scheduler, "connection") as connection:
            cur = mock.MagicMock()
            cur.fetchone.return_value = {"status": "running"}
            cur.fetchall.return_value = [{"id": "open-step", "status": "queued"}]
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
            with mock.patch.object(task_scheduler, "release_run_slot") as release:
                with mock.patch.object(
                    task_scheduler.task_lifecycle, "transition_step"
                ) as skip_step:
                    with mock.patch.object(
                        task_scheduler.task_lifecycle, "transition_job"
                    ) as term_job:
                        task_scheduler.finish_job(
                            "job-1", status="failed", error="boom", skip_open_steps=True
                        )
        release.assert_called_once_with()
        skip_step.assert_called()
        term_job.assert_called_once()
        self.assertEqual(term_job.call_args.kwargs.get("to_status"), "failed")


class QueuedStepClaimTests(unittest.TestCase):
    def test_queued_task_cannot_claim_before_admission(self):
        from web.tasks.step_store import claim_step

        with mock.patch("web.tasks.step_store.connection") as connection:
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
        from web.tasks.step_store import claim_step

        step = {
            "id": "step-oldest",
            "job_id": "job-oldest",
            "step_name": "validatefastq",
            "status": "queued",
            "attempt": 0,
            "max_attempts": 3,
            "error": None,
        }
        claimed_row = {**step, "status": "running", "attempt": 1}
        with mock.patch("web.tasks.step_store.connection") as connection:
            cur = mock.MagicMock()
            cur.fetchone.side_effect = [
                step,
                {"status": "running", "cancel_requested": False},
                step,
                claimed_row,
            ]
            connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur

            claimed = claim_step("step-oldest", "worker")

        self.assertEqual(claimed, claimed_row)

    def test_terminal_task_cannot_claim_a_late_retry(self):
        from web.tasks.step_store import claim_step

        with mock.patch("web.tasks.step_store.connection") as connection:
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
    def test_abandon_timeout_feeds_task_level_failure(self):
        from web.tasks import rq_jobs

        with mock.patch.object(
            rq_jobs, "abandon_timeout_running_steps", return_value=["step-stale"]
        ):
            with mock.patch.object(rq_jobs, "on_step_finished") as finished:
                rq_jobs._abandon_timeout_into_task_flow()
        finished.assert_called_once_with("step-stale", "failed")


if __name__ == "__main__":
    unittest.main()
