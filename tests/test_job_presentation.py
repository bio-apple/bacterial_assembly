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
        from web.job_presentation import job_detail, job_report_model

        row = self._row()
        step_view = {"failures": [], "work_items": [], "progress": {}}

        def fake_connection():
            return mock.MagicMock(
                __enter__=mock.Mock(return_value=mock.MagicMock()),
                __exit__=mock.Mock(return_value=False),
            )

        with mock.patch(
            "web.job_presentation.linked_sample",
            return_value=("s1", [{"key": "样本编号", "value": "s1"}], None),
        ), mock.patch(
            "web.job_presentation.pipeline_directories", return_value=[]
        ), mock.patch(
            "web.job_presentation.first_pipeline_text", return_value=None
        ), mock.patch(
            "web.job_presentation.load_fastp_documents", return_value=[]
        ), mock.patch(
            "web.job_presentation.parse_comparison_text", return_value=[]
        ), mock.patch(
            "web.job_presentation.pipeline_comparisons",
            return_value=[{"assembler": "spades", "rows": []}],
        ), mock.patch(
            "web.job_presentation.resource_lines", return_value={}
        ), mock.patch(
            "web.job_presentation.selected_assemblers", return_value=["spades"]
        ), mock.patch(
            "web.job_presentation.input_facts", return_value=[]
        ), mock.patch(
            "web.job_presentation.inputs_ready", return_value=False
        ), mock.patch(
            "web.job_presentation.qc_sheet", return_value={"rows": []}
        ), mock.patch(
            "web.job_presentation.fastp_html_file", return_value=None
        ), mock.patch(
            "web.job_presentation.result_sources_present", return_value=False
        ):
            detail = job_detail(fake_connection, row, step_view)
            report = job_report_model(fake_connection, row, step_view)
        self.assertFalse(detail["report_ready"])
        self.assertIsNone(report)

    def test_load_analysis_result_ready_when_versions(self):
        from web.job_presentation import load_analysis_result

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
            "web.job_presentation.linked_sample", return_value=("s1", [], None)
        ), mock.patch(
            "web.job_presentation.pipeline_directories", return_value=[]
        ), mock.patch(
            "web.job_presentation.first_pipeline_text", side_effect=first_text
        ), mock.patch(
            "web.job_presentation.load_fastp_documents", return_value=[]
        ), mock.patch(
            "web.job_presentation.parse_comparison_text", return_value=[]
        ), mock.patch(
            "web.job_presentation.pipeline_comparisons", return_value=[{}]
        ), mock.patch(
            "web.job_presentation.resource_lines", return_value={}
        ), mock.patch(
            "web.job_presentation.selected_assemblers", return_value=["spades"]
        ), mock.patch(
            "web.job_presentation.input_facts", return_value=[]
        ), mock.patch(
            "web.job_presentation.inputs_ready", return_value=True
        ):
            bundle = load_analysis_result(fake_connection, row, step_view)
        self.assertTrue(bundle["report_ready"])
        self.assertTrue((bundle["versions_text"] or "").strip())


if __name__ == "__main__":
    unittest.main()
