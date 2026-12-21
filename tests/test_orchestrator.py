import json
import unittest
from unittest import mock


class OrchestratorGraphTests(unittest.TestCase):
    def test_validatefastq_success_enqueues_fastp(self):
        from web.tasks import orchestrator

        steps = {
            "validatefastq": {"id": "v1", "step_name": "validatefastq", "step_type": "validatefastq"},
            "fastp": {"id": "f1", "step_name": "fastp", "step_type": "fastp"},
            "spades": {"id": "a1", "step_name": "spades", "step_type": "assembly"},
        }
        job = {"id": "j1", "assemblers": json.dumps(["spades"]), "status": "running"}

        with mock.patch.object(orchestrator, "connection") as conn_ctx:
            cur = mock.MagicMock()
            cur.fetchone.side_effect = [
                {"id": "v1", "job_id": "j1", "step_name": "validatefastq", "step_type": "validatefastq"},
                job,
            ]
            cur.fetchall.return_value = list(steps.values())
            conn = mock.MagicMock()
            conn.cursor.return_value.__enter__.return_value = cur
            conn_ctx.return_value.__enter__.return_value = conn
            with mock.patch.object(orchestrator, "_steps_by_name", return_value=steps):
                with mock.patch.object(orchestrator, "enqueue_step") as enqueue:
                    orchestrator.on_step_finished("v1", "succeeded")
        enqueue.assert_called_once_with("f1", "qc")

    def test_fastp_success_enqueues_assemblies(self):
        from web.tasks import orchestrator

        steps = {
            "fastp": {"id": "f1", "step_name": "fastp", "step_type": "fastp"},
            "spades": {"id": "a1", "step_name": "spades", "step_type": "assembly"},
            "quast:spades": {"id": "q1", "step_name": "quast:spades", "step_type": "quast"},
            "summary": {"id": "s1", "step_name": "summary", "step_type": "summary"},
        }
        job = {"id": "j1", "assemblers": json.dumps(["spades"]), "status": "running"}

        with mock.patch.object(orchestrator, "connection") as conn_ctx:
            cur = mock.MagicMock()
            cur.fetchone.side_effect = [
                {"id": "f1", "job_id": "j1", "step_name": "fastp", "step_type": "fastp"},
                job,
            ]
            cur.fetchall.return_value = list(steps.values())
            conn = mock.MagicMock()
            conn.cursor.return_value.__enter__.return_value = cur
            conn_ctx.return_value.__enter__.return_value = conn
            with mock.patch.object(orchestrator, "_steps_by_name", return_value=steps):
                with mock.patch.object(orchestrator, "enqueue_step") as enqueue:
                    orchestrator.on_step_finished("f1", "succeeded")
        enqueue.assert_called_once_with("a1", "assembly")

    def test_assembly_failure_skips_quast(self):
        from web.tasks import orchestrator

        steps = {
            "spades": {
                "id": "a1",
                "job_id": "j1",
                "step_name": "spades",
                "step_type": "assembly",
                "software": "spades",
            },
            "quast:spades": {"id": "q1", "step_name": "quast:spades"},
            "summary": {"id": "s1", "step_name": "summary", "status": "pending"},
        }
        job = {"id": "j1", "assemblers": json.dumps(["spades"]), "status": "running"}
        with mock.patch.object(orchestrator, "connection") as conn_ctx:
            cur = mock.MagicMock()
            cur.fetchone.side_effect = [steps["spades"], job]
            conn = mock.MagicMock()
            conn.cursor.return_value.__enter__.return_value = cur
            conn_ctx.return_value.__enter__.return_value = conn
            with mock.patch.object(orchestrator, "_steps_by_name", return_value=steps):
                with mock.patch.object(orchestrator, "enqueue_step"):
                    with mock.patch.object(orchestrator, "_skip_step") as skip:
                        with mock.patch.object(
                            orchestrator, "_assemblies_terminal", return_value=True
                        ):
                            with mock.patch.object(
                                orchestrator, "_quasts_terminal", return_value=True
                            ):
                                with mock.patch.object(
                                    orchestrator, "_maybe_enqueue_summary"
                                ) as maybe:
                                    orchestrator.on_step_finished("a1", "failed")
        skip.assert_called_once()
        maybe.assert_called_once_with("j1")

    def test_successor_delivery_failure_does_not_raise(self):
        from web.tasks import orchestrator

        steps = {
            "validatefastq": {
                "id": "v1",
                "step_name": "validatefastq",
                "step_type": "validatefastq",
            },
            "fastp": {"id": "f1", "step_name": "fastp", "step_type": "fastp"},
        }
        job = {"id": "j1", "assemblers": "[]", "status": "running"}
        with mock.patch.object(orchestrator, "connection") as conn_ctx:
            cur = mock.MagicMock()
            cur.fetchone.side_effect = [
                {
                    "id": "v1",
                    "job_id": "j1",
                    "step_name": "validatefastq",
                    "step_type": "validatefastq",
                },
                job,
            ]
            conn = mock.MagicMock()
            conn.cursor.return_value.__enter__.return_value = cur
            conn_ctx.return_value.__enter__.return_value = conn
            with mock.patch.object(orchestrator, "_steps_by_name", return_value=steps):
                with mock.patch.object(
                    orchestrator,
                    "enqueue_step",
                    side_effect=RuntimeError("redis down"),
                ):
                    orchestrator.on_step_finished("v1", "succeeded")


class TaskBackendTests(unittest.TestCase):
    def test_default_is_postgres_rq(self):
        from web.tasks.task_backend import task_backend

        with mock.patch.dict("os.environ", {}, clear=False):
            import os

            os.environ.pop("TASK_BACKEND", None)
            self.assertEqual(task_backend(), "postgres_rq")
            os.environ["TASK_BACKEND"] = ""
            self.assertEqual(task_backend(), "postgres_rq")


class StepRunnerScriptTests(unittest.TestCase):
    def test_script_directory_is_repository_scripts(self):
        from web.tasks.step_runners import SCRIPTS

        self.assertTrue((SCRIPTS / "run_fastp.py").is_file())
        self.assertTrue((SCRIPTS / "summarize_quast.py").is_file())
        self.assertNotEqual(SCRIPTS.parent.name, "web")

    def test_script_failure_reports_child_output(self):
        import tempfile
        from pathlib import Path

        from web.tasks import step_runners

        completed = mock.Mock(
            returncode=2,
            stdout="can't open file 'web/scripts/run_fastp.py': [Errno 2] No such file or directory\n",
        )
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "run.log"
            with mock.patch.object(step_runners.subprocess, "run", return_value=completed):
                with self.assertRaises(RuntimeError) as caught:
                    step_runners._run_script(
                        "run_fastp.py",
                        ["--r1", "r1", "--r2", "r2"],
                        log_path,
                        Path(tmp) / "versions.txt",
                        1,
                        {"id": "job-1", "log_path": str(Path(tmp) / "job.log")},
                        step_name="fastp",
                        step_id="step-1",
                    )
        self.assertIn("can't open file", str(caught.exception))
        self.assertNotIn("returned non-zero exit status", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
