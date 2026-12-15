"""Report export files: Excel-friendly TSV encoding."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from web.read_models.report_io import store_report_files


class ReportIoTests(unittest.TestCase):
    def test_store_report_tsv_uses_utf8_bom_for_excel(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job_id = "12345678-1234-1234-1234-123456789abc"
            app = mock.Mock()
            app.config = {"REPORTS_ROOT": root}
            with mock.patch("web.read_models.report_io.current_app", app):
                _, tsv_path = store_report_files(
                    job_id,
                    "<html>ok</html>",
                    "section\tkey\tassembler\tvalue\nparameter\t样本编号\t\tisolate_01\n",
                )
            raw = tsv_path.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), raw[:8])
            text = raw.decode("utf-8-sig")
            self.assertIn("样本编号", text)
            self.assertFalse(text.startswith("\ufeff"))
            html_raw = (root / job_id / "report.html").read_bytes()
            self.assertFalse(html_raw.startswith(b"\xef\xbb\xbf"))
