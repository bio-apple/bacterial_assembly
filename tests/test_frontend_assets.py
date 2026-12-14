"""Generated frontend assets stay in sync with Python modules."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class FrontendAssetsTests(unittest.TestCase):
    def test_generated_files_match_renderer(self):
        from scripts.generate_frontend_assets import (
            render_fastq_pairing_js,
            render_job_status_js,
            render_openapi_status_enums,
            render_submission_contract_js,
        )

        static = ROOT / "web" / "static"
        self.assertEqual(
            (static / "job_status.js").read_text(encoding="utf-8"),
            render_job_status_js(),
        )
        self.assertEqual(
            (static / "fastq_pairing.js").read_text(encoding="utf-8"),
            render_fastq_pairing_js(),
        )
        self.assertEqual(
            (static / "submission_contract.js").read_text(encoding="utf-8"),
            render_submission_contract_js(),
        )
        openapi = (ROOT / "docs" / "api_contract.openapi.yaml").read_text(encoding="utf-8")
        self.assertEqual(openapi, render_openapi_status_enums(openapi))
        self.assertIn("UPLOAD_STATUS_LABELS", (static / "job_status.js").read_text(encoding="utf-8"))
        self.assertIn("/api/pairing/infer", (static / "fastq_pairing.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
