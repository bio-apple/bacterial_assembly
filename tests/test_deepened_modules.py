"""One interface for length scopes, metric rows, method outcome, and analyzable reads."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.assembly_metrics import METRIC_NAMES
from scripts.length_scopes import assembly_relative, filtered_scopes, length_scope
from scripts.method_run import finished_method_outcome
from scripts.summarize_quast import METRICS, OPTIONAL_METRICS
from web.intake.ingest import require_analyzable_reads, validate_upload_for_analysis
from web.read_models.job_artifacts import assembly_result_relative_path
from web.read_models.job_serialize import format_duration
from web.read_models.reports import KNOWN_METRICS

ROOT = Path(__file__).resolve().parents[1]


class DeepenedModuleTests(unittest.TestCase):
    def test_length_scope_paths_are_one_table(self):
        self.assertEqual([item.min_bp for item in filtered_scopes()], [500, 1000])
        scope = length_scope("gt500")
        self.assertEqual(
            assembly_result_relative_path("spades", "gt500"),
            assembly_relative("spades", scope),
        )
        self.assertEqual(length_scope("original").label, "原始组装")
        self.assertIsNone(assembly_result_relative_path("spades", "other"))

    def test_metric_rows_are_one_list(self):
        self.assertEqual(METRIC_NAMES, METRICS + OPTIONAL_METRICS)
        self.assertEqual(KNOWN_METRICS, METRIC_NAMES)

    def test_partial_completion_is_one_outcome(self):
        ok, failed, status, code = finished_method_outcome(
            ["spades", "megahit"],
            ["spades"],
        )
        self.assertEqual(ok, ["spades"])
        self.assertEqual(failed, ["megahit"])
        self.assertEqual((status, code), ("partial_success", 3))
        self.assertEqual(finished_method_outcome(["spades"], [])[2:], ("failed", 1))
        self.assertEqual(
            finished_method_outcome(["spades"], ["spades"])[2:],
            ("succeeded", 0),
        )

    def test_duration_words(self):
        self.assertEqual(format_duration(5), "5秒")
        self.assertEqual(format_duration(65), "1分 5秒")
        self.assertEqual(format_duration(3661), "1小时 1分")

    def test_analyzable_requires_the_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            r1 = root / "a_R1.fastq"
            r2 = root / "a_R2.fastq"
            r1.write_text("@a\nA\n+\nI\n", encoding="utf-8")
            r2.write_text("@a\nT\n+\nI\n", encoding="utf-8")
            with mock.patch("web.intake.ingest.check_read_pair") as pair:
                validate_upload_for_analysis(r1, log_dir=root / "one")
                pair.assert_not_called()
                require_analyzable_reads(r1, r2, log_dir=root / "pair")
            pair.assert_called_once()

    def test_status_words_are_not_copied_into_the_page_script(self):
        pill = (ROOT / "web/templates/components/status_pill.html").read_text(encoding="utf-8")
        job_js = (ROOT / "web/static/job.js").read_text(encoding="utf-8")
        self.assertNotIn("排队中", pill)
        self.assertNotIn("部分完成", job_js)
        self.assertNotIn("statusLabels", job_js)


if __name__ == "__main__":
    unittest.main()
