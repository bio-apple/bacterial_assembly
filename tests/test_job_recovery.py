import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock


class WorkItemLayoutTests(unittest.TestCase):
    def test_assembly_paths_stay_inside_method_directory(self):
        from web.work_item_layout import work_item_output_paths

        job = {"output_dir": "/data/jobs/j1/output"}
        step = {"step_type": "assembly", "software": "spades", "step_name": "spades"}
        paths = work_item_output_paths(job, step)
        self.assertTrue(
            any(path.name == "spades" and path.parent.name == "assemblies" for path in paths)
        )
        self.assertFalse(any("quast" in path.parts for path in paths))

    def test_clear_removes_only_listed_outputs(self):
        from web.work_item_layout import clear_work_item_outputs

        with TemporaryDirectory() as raw:
            root = Path(raw)
            work = root / "work"
            fastp = work / "fastp"
            other = work / "assemblies" / "spades"
            fastp.mkdir(parents=True)
            other.mkdir(parents=True)
            (fastp / "x.fq").write_text("a", encoding="utf-8")
            (other / "contigs.fasta").write_text("b", encoding="utf-8")
            job = {"output_dir": str(root / "output")}
            step = {"step_type": "fastp", "step_name": "fastp"}
            clear_work_item_outputs(job, step)
            self.assertFalse(fastp.exists())
            self.assertTrue((other / "contigs.fasta").is_file())


class RecoveryFlowTests(unittest.TestCase):
    def test_non_leader_skips_strategy_but_still_releases_slot(self):
        from web import job_recovery

        with mock.patch.object(job_recovery, "_try_begin_recovery_leadership", return_value=None):
            with mock.patch.object(job_recovery, "_advance_queue_after_recovery") as advance:
                with mock.patch.object(job_recovery, "_finish_cancelling_jobs") as finish:
                    summary = job_recovery.recover_interrupted_analysis()
        self.assertTrue(summary["skipped"])
        advance.assert_called_once_with()
        finish.assert_not_called()

    def test_recovery_order_cancel_then_redo_then_release(self):
        from web import job_recovery

        running_step = {
            "id": "step-1",
            "job_id": "job-1",
            "worker_type": "qc",
            "step_type": "fastp",
            "step_name": "fastp",
            "software": "fastp",
            "status": "running",
            "attempt": 2,
        }
        job = {
            "id": "job-1",
            "owner": "alice",
            "sample": "s1",
            "output_dir": "/data/jobs/job-1/output",
            "status": "running",
        }
        reset_step = dict(running_step, status="queued", attempt=1)
        order = []
        leader = mock.MagicMock()

        def finish_cancel():
            order.append("cancel")
            return ["cancel-job"]

        def stop(job_id):
            order.append("stop:" + job_id)

        def clear(job_row, step):
            order.append("clear:" + str(step["id"]))

        def note(db, owner, sample, job_id, kind):
            order.append("notice:" + kind)

        def release():
            order.append("release")

        with mock.patch.object(job_recovery, "_try_begin_recovery_leadership", return_value=leader):
            with mock.patch.object(job_recovery, "_end_recovery_leadership") as end:
                with mock.patch.object(
                    job_recovery, "_finish_cancelling_jobs", side_effect=finish_cancel
                ):
                    with mock.patch.object(job_recovery, "connection") as connection:
                        cur = mock.MagicMock()
                        connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
                        with mock.patch.object(job_recovery, "acquire_scheduler_lock"):
                            with mock.patch.object(
                                job_recovery,
                                "_list_interrupted_running_steps",
                                return_value=[running_step],
                            ):
                                with mock.patch.object(
                                    job_recovery, "_load_job", return_value=job
                                ):
                                    with mock.patch.object(
                                        job_recovery, "_stop_job_containers", side_effect=stop
                                    ):
                                        with mock.patch.object(
                                            job_recovery,
                                            "clear_work_item_outputs",
                                            side_effect=clear,
                                        ):
                                            with mock.patch.object(
                                                job_recovery,
                                                "resume_reset_interrupted_step",
                                                return_value=reset_step,
                                            ):
                                                with mock.patch.object(
                                                    job_recovery, "note_job", side_effect=note
                                                ):
                                                    with mock.patch.object(
                                                        job_recovery,
                                                        "_advance_queue_after_recovery",
                                                        side_effect=release,
                                                    ):
                                                        summary = (
                                                            job_recovery.recover_interrupted_analysis()
                                                        )

        end.assert_called_once_with(leader)
        self.assertEqual(
            order,
            [
                "cancel",
                "stop:job-1",
                "clear:step-1",
                "notice:resumed",
                "release",
            ],
        )
        self.assertFalse(summary["skipped"])
        self.assertEqual(summary["cancelled"], ["cancel-job"])
        self.assertEqual(summary["redelivered_steps"], ["step-1"])
        self.assertEqual(summary["resumed_jobs"], ["job-1"])

    def test_reset_sql_decrements_attempt_without_marking_failed(self):
        from web import task_lifecycle
        from web.step_store import resume_reset_interrupted_step

        cur = mock.MagicMock()
        running = {
            "id": "step-1",
            "job_id": "job-1",
            "attempt": 1,
            "status": "running",
            "job_status": "running",
            "cancel_requested": False,
            "worker_type": "qc",
        }
        cur.fetchone.return_value = running
        reset_row = {**running, "status": "queued", "attempt": 0}
        with mock.patch.object(
            task_lifecycle,
            "transition_step",
            return_value=reset_row,
        ) as transition:
            with mock.patch.object(task_lifecycle, "enqueue_outbox"):
                row = resume_reset_interrupted_step(cur, "step-1")
        self.assertEqual(row["status"], "queued")
        transition.assert_called_once()
        self.assertTrue(transition.call_args.kwargs.get("refund_attempt"))
        self.assertEqual(transition.call_args.kwargs.get("to_status"), "queued")


class ServiceRestartAllowsActiveJobsTests(unittest.TestCase):
    def test_restart_route_schedules_even_without_idle_check(self):
        from functools import wraps
        from types import SimpleNamespace

        from flask import Blueprint, Flask, abort, get_flashed_messages, request, session

        app = Flask(__name__)
        app.config["SECRET_KEY"] = "test-secret"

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
        from web.routes.accounts import register_routes

        register_routes(blueprint, hooks)
        app.register_blueprint(blueprint)
        app.add_url_rule(
            "/device",
            endpoint="device_info",
            view_func=lambda: " ".join(get_flashed_messages()),
        )
        client = app.test_client()
        with client.session_transaction() as state:
            state["username"] = "admin"
            state["csrf_token"] = "test-csrf"

        with mock.patch("web.routes.accounts.request_service_restart") as restart:
            response = client.post(
                "/admin/services/restart",
                data={"csrf_token": "test-csrf"},
                follow_redirects=True,
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("断点续跑".encode(), response.data)
        restart.assert_called_once()


if __name__ == "__main__":
    unittest.main()
