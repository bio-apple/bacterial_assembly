"""Recorded fastp and QUAST fields. Missing values stay visible and are not zero."""

import csv
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.summarize_quast import main
from web.job_artifacts import overlay_ns_per_100k
from web.reports import qc_metrics, qc_sheet


class ReportMetricTests(unittest.TestCase):
    def test_fastp_records_adapter_trim_and_marks_absent_fields(self):
        recorded = qc_metrics(
            [
                {
                    "name": "sample_fastp.json",
                    "payload": {
                        "adapter_cutting": {"adapter_trimmed_reads": 24},
                        "summary": {"before_filtering": {"total_reads": 10}},
                    },
                }
            ]
        )
        values = {item["label"]: item["value"] for item in recorded["metrics"]}
        self.assertEqual(values["接头修剪 reads"], "24")
        self.assertEqual(values["过滤前总 reads"], "10")
        self.assertEqual(values["过滤后总 reads"], "暂无数据")
        self.assertNotIn("0", values["过滤后总 reads"])

    def test_fastp_keeps_a_recorded_zero(self):
        recorded = qc_metrics(
            [
                {
                    "payload": {"adapter_cutting": {"adapter_trimmed_reads": 0}},
                }
            ]
        )
        values = {item["label"]: item["value"] for item in recorded["metrics"]}
        self.assertEqual(values["接头修剪 reads"], "0")

    def test_read_and_base_counts_group_thousands_on_display_only(self):
        payload = {
            "summary": {
                "before_filtering": {
                    "total_reads": 386700,
                    "total_bases": 58005000,
                    "q30_rate": 0.906,
                },
                "after_filtering": {"total_reads": 386700, "total_bases": 58004068},
            },
            "filtering_result": {"passed_filter_reads": 386700, "too_short_reads": 12},
        }
        recorded = qc_metrics([{"payload": payload}])
        values = {item["label"]: item for item in recorded["metrics"]}
        self.assertEqual(values["过滤前总 reads"]["value"], "386700")
        self.assertEqual(values["过滤前总 reads"]["display"], "386,700")
        self.assertEqual(values["过滤前总碱基数"]["display"], "58,005,000")
        self.assertEqual(values["过滤后总碱基数"]["display"], "58,004,068")
        self.assertEqual(values["通过过滤的 reads"]["display"], "386,700")
        self.assertEqual(values["过短 reads"]["display"], "12")
        self.assertEqual(values["过滤前 Q30 比例"]["display"], values["过滤前 Q30 比例"]["value"])
        self.assertNotIn(",", values["过滤前 Q30 比例"]["value"])
        sheet = qc_sheet([{"payload": payload}])
        rows = {row["label"]: row for row in sheet["rows"]}
        self.assertEqual(rows["reads"]["before"]["text"], "386,700")
        self.assertEqual(rows["碱基数"]["after"]["text"], "58,004,068")
        self.assertEqual(rows["Q30"]["before"]["text"], "90.6%")
        self.assertNotIn(",", rows["Q30"]["before"]["raw"])

    def test_summary_keeps_n_rate_and_does_not_invent_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            present = root / "quast" / "spades"
            absent = root / "quast" / "megahit"
            present.mkdir(parents=True)
            absent.mkdir(parents=True)
            present.joinpath("report.tsv").write_text(
                "# contigs\t6\nTotal length\t100\nLargest contig\t40\n"
                "N50\t20\nL50\t2\nGC (%)\t31.6\n# N's per 100 kbp\t0.00\n",
                encoding="utf-8",
            )
            absent.joinpath("report.tsv").write_text(
                "# contigs\t1\nTotal length\t10\nLargest contig\t10\n"
                "N50\t10\nL50\t1\nGC (%)\t50\n",
                encoding="utf-8",
            )
            with mock.patch.object(
                sys,
                "argv",
                [
                    "summarize_quast.py",
                    "--outdir",
                    str(root),
                    "--assembler",
                    "spades",
                    "--assembler",
                    "megahit",
                ],
            ):
                code = main()
            self.assertEqual(code, 0)
            with (root / "comparison.tsv").open(encoding="utf-8") as handle:
                rows = list(csv.reader(handle, delimiter="\t"))
        self.assertEqual(rows[0][-1], "# N's per 100 kbp")
        self.assertNotIn("Genome fraction", rows[0])
        self.assertEqual(rows[1][-1], "0.00")
        self.assertEqual(rows[2][-1], "暂无数据")

    def test_existing_summary_overlays_n_rate_from_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = root / "quast" / "spades"
            report.mkdir(parents=True)
            report.joinpath("report.tsv").write_text(
                "# N's per 100 kbp\t1.50\n",
                encoding="utf-8",
            )
            rows = overlay_ns_per_100k(
                [root],
                [{"assembler": "spades", "metrics": {"N50": "20"}}, {"assembler": "megahit", "metrics": {}}],
            )
        self.assertEqual(rows[0]["metrics"]["# N's per 100 kbp"], "1.50")
        self.assertEqual(rows[1]["metrics"]["# N's per 100 kbp"], "暂无数据")


if __name__ == "__main__":
    unittest.main()
