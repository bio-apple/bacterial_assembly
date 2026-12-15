"""分析结果读模型：detail 与 report 共用 report_ready。"""

from __future__ import annotations

import unittest
from unittest import mock


class AnalysisResultReadTests(unittest.TestCase):
    def _row(self):
        return {
            "sample": "s1",
            "owner": "alice",
            "output_dir": "/jobs/x/output",
            "assemblers": '["spades"]',
            "threads": 2,
            "spades_kmers": None,
            "spades_careful": False,
            "error": None,
            "status": "failed",
        }

    def test_job_report_none_when_detail_not_ready(self):
        from web.read_models.job_presentation import job_detail, job_report_model

        row = self._row()
        step_view = {"failures": [], "work_items": [], "progress": {}}

        def fake_connection():
            return mock.MagicMock(
                __enter__=mock.Mock(return_value=mock.MagicMock()),
                __exit__=mock.Mock(return_value=False),
            )

        with mock.patch(
            "web.read_models.job_presentation.linked_sample",
            return_value=("s1", [{"key": "样本编号", "value": "s1"}], None),
        ), mock.patch(
            "web.read_models.job_presentation.pipeline_directories", return_value=[]
        ), mock.patch(
            "web.read_models.job_presentation.first_pipeline_text", return_value=None
        ), mock.patch(
            "web.read_models.job_presentation.load_fastp_documents", return_value=[]
        ), mock.patch(
            "web.read_models.job_presentation.parse_comparison_text", return_value=[]
        ), mock.patch(
            "web.read_models.job_presentation.pipeline_comparisons",
            return_value=[{"assembler": "spades", "rows": []}],
        ), mock.patch(
            "web.read_models.job_presentation.resource_lines", return_value={}
        ), mock.patch(
            "web.read_models.job_presentation.selected_assemblers", return_value=["spades"]
        ), mock.patch(
            "web.read_models.job_presentation.input_facts", return_value=[]
        ), mock.patch(
            "web.read_models.job_presentation.inputs_ready", return_value=False
        ), mock.patch(
            "web.read_models.job_presentation.qc_sheet", return_value={"rows": []}
        ), mock.patch(
            "web.read_models.job_presentation.fastp_html_file", return_value=None
        ), mock.patch(
            "web.read_models.job_presentation.result_sources_present", return_value=False
        ):
            detail = job_detail(fake_connection, row, step_view)
            report = job_report_model(fake_connection, row, step_view)
        self.assertFalse(detail["report_ready"])
        self.assertIsNone(report)

    def test_load_analysis_result_ready_when_versions(self):
        from web.read_models.job_presentation import load_analysis_result

        row = self._row()
        row["status"] = "succeeded"
        step_view = {"failures": [], "work_items": [], "progress": {}}

        def fake_connection():
            return mock.MagicMock(
                __enter__=mock.Mock(return_value=mock.MagicMock()),
                __exit__=mock.Mock(return_value=False),
            )

        def first_text(_dirs, name, _limit):
            return "fastp 1\n" if name == "versions.txt" else None

        with mock.patch(
            "web.read_models.job_presentation.linked_sample", return_value=("s1", [], None)
        ), mock.patch(
            "web.read_models.job_presentation.pipeline_directories", return_value=[]
        ), mock.patch(
            "web.read_models.job_presentation.first_pipeline_text", side_effect=first_text
        ), mock.patch(
            "web.read_models.job_presentation.load_fastp_documents", return_value=[]
        ), mock.patch(
            "web.read_models.job_presentation.parse_comparison_text", return_value=[]
        ), mock.patch(
            "web.read_models.job_presentation.pipeline_comparisons", return_value=[{}]
        ), mock.patch(
            "web.read_models.job_presentation.resource_lines", return_value={}
        ), mock.patch(
            "web.read_models.job_presentation.selected_assemblers", return_value=["spades"]
        ), mock.patch(
            "web.read_models.job_presentation.input_facts", return_value=[]
        ), mock.patch(
            "web.read_models.job_presentation.inputs_ready", return_value=True
        ):
            bundle = load_analysis_result(fake_connection, row, step_view)
        self.assertTrue(bundle["report_ready"])
        self.assertTrue((bundle["versions_text"] or "").strip())

    def test_job_monitor_payload_details_and_results(self):
        from web.read_models.job_presentation import job_monitor_payload, job_page_model

        row = self._row()
        row.update(
            {
                "id": "job-1",
                "module_id": "genome_assembly",
                "assemblers": '["spades"]',
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-01T00:01:00Z",
                "started_at": "2026-01-01T00:00:30Z",
                "completed_at": None,
                "archive_path": None,
                "log_path": None,
                "sample_id": None,
                "sequencing_batch_id": None,
            }
        )
        step_view = {
            "failures": [],
            "work_items": [{"name": "fastp", "status": "succeeded"}],
            "progress": {"status": "running"},
        }
        detail = {"report_ready": False}

        def fake_connection():
            return mock.MagicMock(
                __enter__=mock.Mock(return_value=mock.MagicMock()),
                __exit__=mock.Mock(return_value=False),
            )

        queue_wait = {
            "queue_position": None,
            "ahead_count": None,
            "wait_reason": None,
            "wait_reason_label": None,
            "slot_elapsed_seconds": None,
            "slot_elapsed_label": None,
            "resumed_notice": None,
        }
        with mock.patch(
            "web.read_models.job_presentation.job_step_view", return_value=step_view
        ), mock.patch(
            "web.read_models.job_presentation.job_detail", return_value=detail
        ), mock.patch(
            "web.read_models.job_presentation.serialize_job",
            side_effect=lambda _row: {"id": "job-1", "status": "running"},
        ), mock.patch(
            "web.read_models.queue_wait_read.queue_wait_for_job",
            return_value=queue_wait,
        ):
            page = job_page_model(fake_connection, row)
            details = job_monitor_payload(fake_connection, row, view="details")
            results = job_monitor_payload(fake_connection, row, view="results")
        self.assertEqual(page["work_items"], step_view["work_items"])
        self.assertEqual(page["progress"], step_view["progress"])
        self.assertEqual(page["detail"], detail)
        self.assertEqual(page["job"]["queue_wait"], queue_wait)
        self.assertEqual(details["work_items"], step_view["work_items"])
        self.assertEqual(details["detail"], detail)
        self.assertEqual(details["queue_wait"], queue_wait)
        self.assertEqual(results["work_items"], [])
        self.assertIsNone(results["detail"])


class OverviewListReadTests(unittest.TestCase):
    def test_overview_for_owner_shapes_counts_and_recent(self):
        from web.read_models.job_list_read import overview_for_owner

        rows = [
            {
                "id": "j1",
                "module_id": "genome_assembly",
                "status": "succeeded",
                "assemblers": "[]",
                "threads": 1,
                "sample": "s1",
                "archive_path": "/a.zip",
                "created_at": "2026-01-02T00:00:00Z",
                "updated_at": "2026-01-02T00:00:00Z",
                "started_at": None,
                "completed_at": None,
                "error": None,
                "owner": "alice",
                "spades_kmers": None,
                "spades_careful": False,
                "log_path": None,
                "output_dir": "/o",
                "sample_id": None,
                "sequencing_batch_id": None,
            }
        ]

        class Cursor:
            def __init__(self, payload):
                self._payload = payload

            def fetchall(self):
                return self._payload

            def fetchone(self):
                return self._payload[0] if self._payload else None

        calls = []

        def fake_execute(_db, query, params):
            calls.append(query)
            if "GROUP BY status" in query:
                return Cursor([{"status": "succeeded", "total": 1}])
            if "archive_path IS NOT NULL" in query:
                return Cursor(rows)
            return Cursor(rows)

        def fake_connection():
            return mock.MagicMock(
                __enter__=mock.Mock(return_value=object()),
                __exit__=mock.Mock(return_value=False),
            )

        with mock.patch("web.read_models.job_list_read.execute", side_effect=fake_execute), mock.patch(
            "web.read_models.job_list_read.serialize_job",
            side_effect=lambda row: {
                "id": row["id"],
                "module_id": row["module_id"],
                "archive_available": True,
            },
        ):
            payload = overview_for_owner(
                fake_connection,
                "alice",
                {"genome_assembly": {"name": "基因组组装", "code": "GA"}},
            )
        self.assertEqual(payload["counts"]["succeeded"], 1)
        self.assertEqual(payload["total_count"], 1)
        self.assertEqual(payload["recent_jobs"][0]["module_name"], "基因组组装")
        self.assertEqual(len(payload["reports"]), 1)
        self.assertEqual(len(calls), 3)


class AggregateProgressTests(unittest.TestCase):
    def test_aggregate_step_progress_counts_finished(self):
        from web.read_models.step_read_model import aggregate_step_progress

        row = {
            "id": "job-1",
            "status": "running",
            "assemblers": '["spades"]',
        }
        items = [
            {"status": "succeeded"},
            {"status": "failed"},
            {"status": "running"},
            {"status": "queued"},
        ]
        with mock.patch(
            "web.read_models.step_read_model.load_work_items", return_value=items
        ):
            progress = aggregate_step_progress(row)
        self.assertEqual(
            progress,
            {"finished_steps": 2, "total_steps": 4, "percent": 50},
        )


if __name__ == "__main__":
    unittest.main()
