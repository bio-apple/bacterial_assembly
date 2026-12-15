"""Recorded fastp and QUAST fields. Missing values stay visible and are not zero."""

import csv
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flask import Flask, render_template

from scripts.summarize_quast import main
from web.read_models.job_artifacts import (
    assembly_result_relative_path,
    overlay_ns_per_100k,
    pipeline_comparisons,
)
from web.read_models.reports import KNOWN_METRICS, qc_metrics, qc_sheet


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

    def test_comparison_links_only_existing_fasta_for_each_scope(self):
        self.assertEqual(
            assembly_result_relative_path("spades", "original"),
            "assemblies/spades/contigs.fasta",
        )
        self.assertIsNone(assembly_result_relative_path("unknown", "original"))
        self.assertIsNone(assembly_result_relative_path("spades", "../secret"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "jobs" / "job-1" / "output"
            files = (
                "assemblies/spades/contigs.fasta",
                "assemblies/megahit/final.contigs.fa",
                "assemblies/spades/contigs_gt500bp.fasta",
                "assemblies/megahit/contigs_gt1000bp.fasta",
                "quast/spades/gt500bp/report.tsv",
                "quast/megahit/gt1000bp/report.tsv",
            )
            for relative in files:
                path = output / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.suffix == ".tsv":
                    n50 = "30" if "gt500bp" in relative else "40"
                    payload = (
                        "# contigs\t2\nTotal length\t100\nLargest contig\t80\n"
                        f"N50\t{n50}\nL50\t2\nGC (%)\t40.0\n"
                        "# N's per 100 kbp\t0.00\nGenome fraction\t99.0\n"
                    )
                else:
                    payload = ">contig\nACGT\n"
                path.write_text(payload, encoding="utf-8")

            app = Flask(
                "assembly-download-test",
                template_folder=str(Path(__file__).parents[1] / "web" / "templates"),
            )
            app.config["DATA_ROOT"] = root
            app.add_url_rule(
                "/api/jobs/<job_id>/assemblies/<assembler>/<scope>/download",
                endpoint="download_assembly_result",
                view_func=lambda **_kwargs: "",
            )
            with app.app_context():
                comparisons = pipeline_comparisons(
                    str(output),
                    ["spades", "megahit"],
                    [
                        {
                            "assembler": "spades",
                            "metrics": {
                                "# contigs": "6",
                                "Total length": "200",
                                "Largest contig": "120",
                                "N50": "10",
                                "L50": "3",
                                "GC (%)": "40.0",
                                "# N's per 100 kbp": "0.00",
                            },
                        },
                        {
                            "assembler": "megahit",
                            "metrics": {
                                "# contigs": "7",
                                "Total length": "210",
                                "Largest contig": "130",
                                "N50": "20",
                                "L50": "3",
                                "GC (%)": "41.0",
                                "# N's per 100 kbp": "0.00",
                            },
                        },
                    ],
                    [output],
                )
                downloads = {
                    item["scope"]: [download["id"] for download in item["downloads"]]
                    for item in comparisons
                }
                with app.test_request_context():
                    html = render_template(
                        "assembler_comparison.html",
                        comparisons=comparisons,
                        job={"id": "job-1"},
                    )

        self.assertEqual(downloads["original"], ["spades", "megahit"])
        self.assertEqual(downloads["gt500"], ["spades"])
        self.assertEqual(downloads["gt1000"], ["megahit"])
        self.assertIn("/assemblies/spades/original/download", html)
        self.assertIn("/assemblies/spades/gt500/download", html)
        self.assertIn("/assemblies/megahit/gt1000/download", html)
        self.assertNotIn("/assemblies/megahit/gt500/download", html)
        self.assertNotIn("metric-charts", html)
        for comparison in comparisons:
            self.assertEqual(
                [metric["name"] for metric in comparison["metrics"]],
                list(KNOWN_METRICS),
            )
        values_by_scope = {
            comparison["scope"]: {
                column["id"]: {
                    metric["name"]: metric["cells"][index]["text"]
                    for metric in comparison["metrics"]
                }
                for index, column in enumerate(comparison["columns"])
            }
            for comparison in comparisons
        }
        self.assertEqual(values_by_scope["original"]["spades"]["N50"], "10")
        self.assertEqual(values_by_scope["gt500"]["spades"]["N50"], "30")
        self.assertEqual(values_by_scope["gt1000"]["megahit"]["N50"], "40")


if __name__ == "__main__":
    unittest.main()
