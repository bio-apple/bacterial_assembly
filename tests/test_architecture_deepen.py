import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class JobPathsTests(unittest.TestCase):
    def test_work_dir_prefers_sibling_work(self):
        from web.infra.job_paths import work_dir_for_job

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "jobs" / "x" / "output"
            work = root / "jobs" / "x" / "work"
            work.mkdir(parents=True)
            output.mkdir(parents=True)
            self.assertEqual(work_dir_for_job({"output_dir": str(output)}), work)


class PipelineCoreTests(unittest.TestCase):
    def test_contig_map_matches_outcome(self):
        from scripts.assembly_outcome import ASSEMBLER_OUTPUTS
        from scripts.pipeline_core import ASSEMBLY_CONTIGS, ASSEMBLERS

        self.assertEqual(ASSEMBLY_CONTIGS, ASSEMBLER_OUTPUTS)
        self.assertEqual(set(ASSEMBLERS), set(ASSEMBLER_OUTPUTS))


class FinalizeStatusTests(unittest.TestCase):
    def test_finalize_uses_finished_status(self):
        from scripts.assembly_outcome import write_outcome
        from web.tasks import orchestrator

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            write_outcome(
                work,
                "partial_success",
                ["spades", "megahit"],
                ["spades"],
                ["megahit"],
                3,
            )
            (work / "assemblies" / "spades").mkdir(parents=True)
            (work / "assemblies" / "spades" / "contigs.fasta").write_text(">a\nAT\n")
            job = {
                "id": "j1",
                "assemblers": json.dumps(["spades", "megahit"]),
                "output_dir": str(Path(tmp) / "output"),
            }
            assemblies = [
                {"step_name": "spades", "status": "succeeded"},
                {"step_name": "megahit", "status": "failed"},
            ]
            with mock.patch.object(orchestrator, "connection") as conn_ctx:
                cur = mock.MagicMock()
                cur.fetchone.return_value = job
                cur.fetchall.return_value = assemblies
                conn = mock.MagicMock()
                conn.cursor.return_value.__enter__.return_value = cur
                conn_ctx.return_value.__enter__.return_value = conn
                with mock.patch.object(orchestrator, "work_dir_for_job", return_value=work):
                    with mock.patch.object(orchestrator, "_publish_and_archive"):
                        with mock.patch("web.tasks.task_scheduler.finish_job") as finish:
                            orchestrator._finalize_job("j1")
            finish.assert_called_once_with("j1", status="partial_success")


class StepReadModelTests(unittest.TestCase):
    def test_maps_summary_to_comparison(self):
        from web.read_models import step_read_model

        pg_rows = [
            {
                "step_name": "fastp",
                "step_type": "fastp",
                "status": "succeeded",
                "started_at": None,
                "completed_at": None,
                "exit_code": 0,
                "error": None,
            },
            {
                "step_name": "summary",
                "step_type": "summary",
                "status": "succeeded",
                "started_at": None,
                "completed_at": None,
                "exit_code": 0,
                "error": None,
            },
        ]
        with mock.patch.object(step_read_model, "connection") as conn_ctx:
            cur = mock.MagicMock()
            cur.fetchall.return_value = pg_rows
            conn = mock.MagicMock()
            conn.cursor.return_value.__enter__.return_value = cur
            conn_ctx.return_value.__enter__.return_value = conn
            rows = step_read_model.recorded_steps_from_pg("j1", ["spades"])
        names = {row["name"] for row in rows}
        self.assertIn("fastp", names)
        self.assertIn("comparison", names)

    def test_project_progress_uses_step_statuses(self):
        from web.read_models.step_read_model import project_progress, work_item_failures

        items = [
            {
                "name": "fastp",
                "label": "质量过滤",
                "status": "succeeded",
                "started_at": "2026-01-01T00:00:00Z",
                "completed_at": "2026-01-01T00:01:00Z",
                "exit_code": 0,
                "error": None,
                "software": "fastp",
                "group": "fastp",
                "group_title": "fastp",
                "kind": "fastp",
                "step_label": "质量过滤",
            },
            {
                "name": "spades",
                "label": "SPAdes · 组装",
                "status": "failed",
                "started_at": "2026-01-01T00:01:00Z",
                "completed_at": "2026-01-01T00:02:00Z",
                "exit_code": 1,
                "error": "boom",
                "software": "SPAdes",
                "group": "spades",
                "group_title": "SPAdes",
                "kind": "assembly",
                "step_label": "组装",
            },
        ]
        progress = project_progress(items, "failed", updated_at="2026-01-01T00:02:00Z")
        self.assertEqual(progress["groups"][0]["state"], "succeeded")
        self.assertEqual(progress["groups"][1]["state"], "failed")
        self.assertEqual(progress["current"]["id"], "spades")
        self.assertEqual(progress["stages"][0]["state"], "succeeded")
        failures = work_item_failures(items)
        self.assertEqual(failures, [{"id": "spades", "label": "SPAdes · 组装", "detail": "boom"}])


class PagesStyleSyncTests(unittest.TestCase):
    def test_assets_style_matches_web_static(self):
        root = Path(__file__).resolve().parents[1]
        web_css = (root / "web" / "static" / "style.css").read_bytes()
        pages_css = (root / "assets" / "style.css").read_bytes()
        self.assertEqual(web_css, pages_css)


class ResourceEnvTests(unittest.TestCase):
    def test_apply_resource_env_sets_memory(self):
        from web.tasks import rq_jobs

        job = {"id": "j1", "threads": 4}
        with mock.patch.object(
            rq_jobs,
            "read_runtime_limits",
            return_value={"method_memory_gib": 7, "method_threads": 4},
        ):
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("_ASSEMBLY_METHOD_MEMORY_GIB", None)
                rq_jobs._apply_resource_env(job)
                self.assertEqual(os.environ.get("_ASSEMBLY_METHOD_MEMORY_GIB"), "7")
                self.assertEqual(job["_memory_gib"], 7)


class JobSubmitTests(unittest.TestCase):
    def test_enqueue_starts_prepared_task(self):
        from web.intake import analysis_task_intake
        from web.intake.task_acceptance import AnalysisAcceptResult

        accepted = AnalysisAcceptResult(
            job_id="j1",
            status="running",
            admission="admitted",
            delivery="delivered",
        )
        with mock.patch("web.tasks.task_scheduler.start_job", return_value="j1") as start:
            with mock.patch(
                "web.intake.analysis_task_intake.build_accept_result", return_value=accepted
            ) as build:
                result = analysis_task_intake.enqueue_analysis_task(job_id="j1")
        start.assert_called_once_with("j1")
        build.assert_called_once_with("j1")
        self.assertEqual(result.admission, "admitted")
        self.assertEqual(result.delivery, "delivered")
        self.assertEqual(result.status, "running")

    def test_enqueue_compensates_on_failure_without_raising(self):
        from web.intake import analysis_task_intake
        from web.intake.task_acceptance import AnalysisAcceptResult, MSG_DELIVERY_PENDING

        accepted = AnalysisAcceptResult(
            job_id="j1",
            status="queued",
            admission="deferred",
            delivery="pending",
            message=MSG_DELIVERY_PENDING,
        )
        with mock.patch("web.tasks.task_scheduler.start_job", side_effect=RuntimeError("boom")):
            with mock.patch("web.tasks.work_item_delivery.compensate_failed_enqueue") as comp:
                with mock.patch(
                    "web.intake.analysis_task_intake.build_accept_result", return_value=accepted
                ):
                    result = analysis_task_intake.enqueue_analysis_task(job_id="j1")
        comp.assert_called_once_with("j1")
        self.assertEqual(result.admission, "deferred")
        self.assertEqual(result.delivery, "pending")
        self.assertEqual(result.status, "queued")
        self.assertIn("投递", result.message or "")

    def test_enqueue_deferred_when_not_admitted(self):
        from web.intake import analysis_task_intake
        from web.intake.task_acceptance import AnalysisAcceptResult, MSG_ADMISSION_DEFERRED

        accepted = AnalysisAcceptResult(
            job_id="j1",
            status="queued",
            admission="deferred",
            delivery="pending",
            message=MSG_ADMISSION_DEFERRED,
        )
        with mock.patch("web.tasks.task_scheduler.start_job", return_value=None):
            with mock.patch(
                "web.intake.analysis_task_intake.build_accept_result", return_value=accepted
            ):
                result = analysis_task_intake.enqueue_analysis_task(job_id="j1")
        self.assertEqual(result.admission, "deferred")
        self.assertEqual(result.delivery, "pending")
        self.assertIn("延后准入", result.message or "")

    def test_accept_result_api_dict_shape(self):
        from web.intake.task_acceptance import AnalysisAcceptResult

        payload = AnalysisAcceptResult(
            job_id="j1",
            status="queued",
            admission="deferred",
            delivery="pending",
            message="任务已受理；工作项投递稍后自动重试。",
        ).as_api_dict()
        self.assertEqual(payload["job"], {"id": "j1", "status": "queued"})
        self.assertEqual(payload["admission"], "deferred")
        self.assertEqual(payload["delivery"], "pending")
        self.assertIn("投递", payload["message"])

    def test_build_accept_result_running_with_outbox_is_pending(self):
        from web.intake import task_acceptance

        with mock.patch.object(task_acceptance, "connection") as conn_ctx:
            cur = mock.MagicMock()
            cur.fetchone.side_effect = [
                {"id": "j1", "status": "running"},
                {"id": "s1", "status": "queued", "worker_type": "qc"},
                {"1": 1},  # undelivered outbox row
            ]
            conn = mock.MagicMock()
            conn.cursor.return_value.__enter__.return_value = cur
            conn_ctx.return_value.__enter__.return_value = conn
            result = task_acceptance.build_accept_result("j1")
        self.assertEqual(result.admission, "admitted")
        self.assertEqual(result.delivery, "pending")
        self.assertIn("投递", result.message or "")


class CancelPollTests(unittest.TestCase):
    def test_cancel_poll_injection(self):
        from scripts import docker_executor

        docker_executor.reset_executor_for_tests()
        self.assertFalse(docker_executor._job_cancel_requested("j1"))
        docker_executor.set_cancel_poll(lambda job_id: job_id == "j1")
        self.assertTrue(docker_executor._job_cancel_requested("j1"))
        docker_executor.reset_executor_for_tests()


class CancelRequestTests(unittest.TestCase):
    """Mocked connection: ordering only. Real PostgreSQL cancel tests: tests/test_pg_catalog.py."""

    def _fake_connection(self, order, rows):
        class Cur:
            def __init__(self):
                self.last = ""

            def execute(self, sql, *args, **kwargs):
                self.last = sql
                order.append("sql:" + " ".join(sql.split())[:30])

            def fetchone(self):
                return rows.pop(0) if rows else None

            def fetchall(self):
                return []

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class Conn:
            def cursor(self):
                return Cur()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        return lambda: Conn()

    def test_request_cancel_stops_then_terminal(self):
        from web.tasks import task_cancel

        order = []
        rows = [
            {"status": "running", "owner": "u", "sample": "s1"},
            {"status": "cancelled"},
        ]
        with mock.patch.object(task_cancel, "connection", self._fake_connection(order, rows)):
            with mock.patch("web.tasks.task_scheduler.release_run_slot") as schedule_next:
                with mock.patch.object(task_cancel.task_lifecycle, "transition_job"):
                    with mock.patch.object(task_cancel.task_lifecycle, "transition_step"):
                        with mock.patch.object(task_cancel.task_lifecycle, "record_transition"):
                            with mock.patch.object(
                                task_cancel,
                                "_stop_containers",
                                side_effect=lambda j: order.append("stop") or (True, None),
                            ):
                                outcome = task_cancel.request_cancel("j1")
        schedule_next.assert_called_once_with()
        self.assertIn("stop", order)
        terminal = [i for i, item in enumerate(order) if item.startswith("sql:UPDATE jobs")]
        self.assertGreater(len(terminal), 1)
        self.assertLess(order.index("stop"), terminal[-1])
        self.assertTrue(outcome.accepted and outcome.stopped)
        self.assertEqual(outcome.status, "cancelled")
        self.assertEqual(outcome.notice_kind, "cancelled")
        self.assertEqual(outcome.owner, "u")
        self.assertEqual(outcome.sample, "s1")

    def test_stop_failure_never_marks_cancelled(self):
        from web.tasks import task_cancel

        order = []
        rows = [{"status": "running", "owner": "u", "sample": "s1"}]
        factory = self._fake_connection(order, rows)
        with mock.patch.object(task_cancel, "connection", factory):
            with mock.patch("web.tasks.task_scheduler.release_run_slot") as schedule_next:
                with mock.patch.object(task_cancel.task_lifecycle, "transition_job"):
                    with mock.patch.object(task_cancel.task_lifecycle, "transition_step"):
                        with mock.patch.object(task_cancel.task_lifecycle, "record_transition"):
                            with mock.patch.object(
                                task_cancel, "_stop_containers", return_value=(False, "boom")
                            ):
                                outcome = task_cancel.request_cancel("j1")
        schedule_next.assert_not_called()
        self.assertFalse(outcome.stopped)
        self.assertEqual(outcome.status, "cancelling")
        self.assertIsNone(outcome.notice_kind)
        self.assertFalse(any("cancelled" in item for item in order if item.startswith("sql:UPDATE jobs")))

    def test_local_runtime_is_rejected_while_stopping(self):
        from web.tasks import task_cancel

        with mock.patch.dict(os.environ, {"TOOL_RUNTIME": "local"}):
            stopped, reason = task_cancel._stop_containers("j1")
        self.assertFalse(stopped)
        self.assertIn("RuntimeError", reason)

    def test_docker_runtime_failure_reports_not_stopped(self):
        from web.tasks import task_cancel

        with mock.patch.dict(os.environ, {"TOOL_RUNTIME": "docker"}):
            with mock.patch("scripts.docker_executor.get_executor", side_effect=RuntimeError("x")):
                stopped, reason = task_cancel._stop_containers("j1")
        self.assertFalse(stopped)
        self.assertIn("RuntimeError", reason)

    def test_docker_runtime_verifies_no_container_left_running(self):
        from web.tasks import task_cancel

        executor = mock.MagicMock()
        executor.stop_job.return_value = (False, "1 个分析容器仍在运行")
        with mock.patch.dict(os.environ, {"TOOL_RUNTIME": "docker"}):
            with mock.patch("scripts.docker_executor.get_executor", return_value=executor):
                stopped, reason = task_cancel._stop_containers("j1")
        self.assertFalse(stopped)
        self.assertIn("仍在运行", reason)
        executor.stop_job.assert_called_once_with("j1")
        executor.stop_job.return_value = (True, None)
        with mock.patch.dict(os.environ, {"TOOL_RUNTIME": "docker"}):
            with mock.patch("scripts.docker_executor.get_executor", return_value=executor):
                self.assertEqual(task_cancel._stop_containers("j1"), (True, None))


class RegistryBundledLabelTests(unittest.TestCase):
    def test_unicycler_bundled_label(self):
        from scripts.software_registry import clear_registry_cache, load_registry

        clear_registry_cache()
        entry = load_registry()["unicycler"]
        self.assertIn("bundled_spades_label", entry)
        self.assertIn("unicycler", entry["bundled_spades_label"])
        self.assertIn(":latest", entry["image"])


class JobPublishTests(unittest.TestCase):
    def test_archive_results_dir(self):
        from web.tasks.job_publish import archive_results_dir

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results = root / "results"
            results.mkdir()
            (results / "comparison.tsv").write_text("a\n", encoding="utf-8")
            archive = archive_results_dir("job-1", results, root)
            self.assertIsNotNone(archive)
            self.assertTrue(archive.is_file())
            self.assertGreater(archive.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
