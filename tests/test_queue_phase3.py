import os
import unittest
from unittest import mock

from web.migrate_pg import apply_migrations, split_sql
from web.tasks.step_store import is_infra_error


def setUpModule():
    if os.environ.get("DATABASE_URL", "").strip():
        apply_migrations()


class MigrateSqlTests(unittest.TestCase):
    def test_split_sql_skips_comments_and_splits_statements(self):
        script = """
        -- header
        CREATE TABLE a (id INT);
        CREATE TABLE b (id INT);
        """
        parts = split_sql(script)
        self.assertEqual(len(parts), 2)
        self.assertIn("CREATE TABLE a", parts[0])
        self.assertIn("CREATE TABLE b", parts[1])


class InfraErrorTests(unittest.TestCase):
    def test_detects_docker_engine_errors(self):
        self.assertTrue(is_infra_error("Docker Engine is unavailable: timeout"))
        self.assertFalse(is_infra_error("spades exited with code 1"))


class QueueRoutingTests(unittest.TestCase):
    def setUp(self):
        self._outbox_patch = mock.patch(
            "web.tasks.work_item_delivery.task_lifecycle.mark_outbox_delivered"
        )
        self._conn_patch = mock.patch("web.tasks.work_item_delivery.connection")
        self._outbox_patch.start()
        conn = self._conn_patch.start()
        cur = mock.MagicMock()
        conn.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = (
            cur
        )

    def tearDown(self):
        self._outbox_patch.stop()
        self._conn_patch.stop()

    def test_enqueue_routes_qc_and_assembly(self):
        from web.tasks import work_item_delivery
        from web.infra import rq_adapter
        import web.tasks.rq_jobs as rq_jobs

        with mock.patch(
            "web.tasks.work_item_delivery.mark_deliverable",
            return_value={"attempt": 2, "step_name": "noop", "status": "queued"},
        ):
            with mock.patch.object(rq_adapter, "queue") as queue_factory:
                fake_q = mock.Mock()
                fake_q.fetch_job.return_value = None
                queue_factory.return_value = fake_q
                work_item_delivery.deliver_step("step-1", "qc")
                queue_factory.assert_called_with("qc")
                args, kwargs = fake_q.enqueue.call_args
                self.assertIs(args[0], rq_jobs.run_qc_step)
                self.assertEqual(args[1], "step-1")
                self.assertEqual(kwargs["job_id"], "step-step-1-2")

                queue_factory.reset_mock()
                fake_q.reset_mock()
                fake_q.fetch_job.return_value = None
                work_item_delivery.deliver_step("step-2", "assembly")
                queue_factory.assert_called_with("assembly")
                self.assertIs(
                    fake_q.enqueue.call_args.args[0], rq_jobs.run_assembly_step
                )

    def test_enqueue_replaces_finished_rq_dispatch(self):
        from types import SimpleNamespace

        from web.tasks import work_item_delivery
        from web.infra import rq_adapter

        finished = mock.Mock()
        finished.get_status.return_value = SimpleNamespace(value="finished")
        with mock.patch(
            "web.tasks.work_item_delivery.mark_deliverable",
            return_value={"attempt": 1, "step_name": "fastp", "status": "queued"},
        ):
            with mock.patch.object(rq_adapter, "queue") as queue_factory:
                fake_q = mock.Mock()
                fake_q.fetch_job.return_value = finished
                queue_factory.return_value = fake_q
                work_item_delivery.deliver_step("step-1", "qc")
        finished.delete.assert_called_once_with(remove_from_queue=True)
        fake_q.enqueue.assert_called_once()

    def test_enqueue_replaces_orphan_started_rq_dispatch(self):
        from types import SimpleNamespace

        from web.tasks import work_item_delivery
        from web.infra import rq_adapter

        started = mock.Mock()
        started.id = "step-step-1-0"
        started.worker_name = "assembly-1"
        started.get_status.return_value = SimpleNamespace(value="started")
        with mock.patch(
            "web.tasks.work_item_delivery.mark_deliverable",
            return_value={"attempt": 0, "step_name": "unicycler", "status": "queued"},
        ):
            with mock.patch.object(
                rq_adapter, "started_delivery_holder_alive", return_value=False
            ):
                with mock.patch.object(rq_adapter, "queue") as queue_factory:
                    fake_q = mock.Mock()
                    fake_q.fetch_job.return_value = started
                    queue_factory.return_value = fake_q
                    work_item_delivery.deliver_step("step-1", "assembly")
        started.delete.assert_called_once_with(remove_from_queue=True)
        fake_q.enqueue.assert_called_once()

    def test_enqueue_keeps_started_when_holder_alive(self):
        from types import SimpleNamespace

        from web.tasks import work_item_delivery
        from web.infra import rq_adapter

        started = mock.Mock()
        started.worker_name = "assembly-999"
        started.get_status.return_value = SimpleNamespace(value="started")
        with mock.patch(
            "web.tasks.work_item_delivery.mark_deliverable",
            return_value={"attempt": 0, "step_name": "unicycler", "status": "queued"},
        ):
            with mock.patch.object(
                rq_adapter, "started_delivery_holder_alive", return_value=True
            ):
                with mock.patch.object(rq_adapter, "queue") as queue_factory:
                    fake_q = mock.Mock()
                    fake_q.fetch_job.return_value = started
                    queue_factory.return_value = fake_q
                    result = work_item_delivery.deliver_step("step-1", "assembly")
        self.assertIs(result, started)
        started.delete.assert_not_called()
        fake_q.enqueue.assert_not_called()

    def test_started_holder_alive_uses_worker_pid(self):
        from types import SimpleNamespace

        from web.infra import rq_adapter

        job = SimpleNamespace(worker_name="assembly-{}".format(os.getpid()), last_heartbeat=None)
        self.assertTrue(rq_adapter.started_delivery_holder_alive(job))
        job.worker_name = "assembly-2147483646"
        self.assertFalse(rq_adapter.started_delivery_holder_alive(job))


class NoopJobTests(unittest.TestCase):
    def test_qc_noop_claims_and_succeeds(self):
        from web.tasks import rq_jobs

        claimed = {
            "id": "s1",
            "job_id": "j1",
            "step_type": "noop",
            "worker_type": "qc",
            "status": "running",
        }
        with mock.patch.object(rq_jobs, "abandon_timeout_running_steps", return_value=[]):
            with mock.patch.object(rq_jobs, "claim_step", return_value=claimed):
                with mock.patch.object(rq_jobs, "heartbeat_job"):
                    with mock.patch.object(rq_jobs, "heartbeat_step_lease"):
                        with mock.patch.object(rq_jobs, "job_cancel_requested", return_value=False):
                            with mock.patch.object(rq_jobs, "_apply_resource_env"):
                                with mock.patch.object(
                                    rq_jobs.step_runners,
                                    "load_job",
                                    return_value={"id": "j1", "threads": 1},
                                ):
                                    with mock.patch.object(rq_jobs, "finish_step") as finish:
                                        with mock.patch.object(
                                            rq_jobs, "on_step_finished"
                                        ) as nxt:
                                            result = rq_jobs.run_qc_step("s1")
        self.assertEqual(result, "succeeded")
        finish.assert_called_once()
        self.assertEqual(finish.call_args.kwargs["status"], "succeeded")
        nxt.assert_called_once_with("s1", "succeeded")

    def test_success_survives_advance_failure(self):
        from web.tasks import rq_jobs

        claimed = {
            "id": "s1",
            "job_id": "j1",
            "step_type": "noop",
            "worker_type": "qc",
            "status": "running",
        }
        with mock.patch.object(rq_jobs, "abandon_timeout_running_steps", return_value=[]):
            with mock.patch.object(rq_jobs, "claim_step", return_value=claimed):
                with mock.patch.object(rq_jobs, "heartbeat_job"):
                    with mock.patch.object(rq_jobs, "heartbeat_step_lease"):
                        with mock.patch.object(rq_jobs, "job_cancel_requested", return_value=False):
                            with mock.patch.object(rq_jobs, "_apply_resource_env"):
                                with mock.patch.object(
                                    rq_jobs.step_runners,
                                    "load_job",
                                    return_value={"id": "j1", "threads": 1},
                                ):
                                    with mock.patch.object(rq_jobs, "finish_step") as finish:
                                        with mock.patch.object(
                                            rq_jobs,
                                            "on_step_finished",
                                            side_effect=RuntimeError("redis down"),
                                        ):
                                            result = rq_jobs.run_qc_step("s1")
        self.assertEqual(result, "succeeded")
        finish.assert_called_once()
        self.assertEqual(finish.call_args.kwargs["status"], "succeeded")

    def test_claim_none_skips(self):
        from web.tasks import rq_jobs

        with mock.patch.object(rq_jobs, "abandon_timeout_running_steps", return_value=[]):
            with mock.patch.object(rq_jobs, "claim_step", return_value=None):
                self.assertEqual(rq_jobs.run_assembly_step("s1"), "skipped")


if __name__ == "__main__":
    unittest.main()
