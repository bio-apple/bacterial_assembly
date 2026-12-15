"""提交契约: one source feeds the server validators and the generated browser code."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "web" / "static"


class ContractConsumersTests(unittest.TestCase):
    def test_sample_profile_forms_cover_exactly_the_contract_fields(self):
        from web.intake import sample_profile
        from web.intake.submission_contract import BATCH_FIELDS, SAMPLE_PROFILE_FIELDS
        from web.read_models import sample_display

        self.assertEqual(
            tuple(name for name, _ in sample_display.SAMPLE_FIELD_LABELS),
            SAMPLE_PROFILE_FIELDS,
        )
        parsed = sample_profile.parse_sample_profile({})
        self.assertEqual(set(parsed), set(SAMPLE_PROFILE_FIELDS))
        self.assertEqual(
            tuple(name for name, _, _ in sample_profile.BATCH_TEXT_FIELDS), BATCH_FIELDS
        )

    def test_intake_writes_the_contract_profile_columns(self):
        from web.intake import analysis_task_intake
        from web.intake.submission_contract import SAMPLE_PROFILE_FIELDS

        self.assertEqual(
            analysis_task_intake._SAMPLE_PROFILE_COLUMNS, SAMPLE_PROFILE_FIELDS
        )

    def test_sample_id_rule_is_shared_by_intake_and_pairing(self):
        from web.intake import fastq_pairing
        from web.intake.analysis_task_intake import AnalysisIntakeError, parse_sample_name

        good, too_long, bad = "S1.a_b-2", "a" * 65, "-leading"
        self.assertTrue(fastq_pairing.sample_id_valid(good))
        self.assertEqual(parse_sample_name(good), good)
        for value in (too_long, bad, ""):
            self.assertFalse(fastq_pairing.sample_id_valid(value))
            with self.assertRaises(AnalysisIntakeError):
                parse_sample_name(value)

    def test_kmer_rule_agrees_with_the_spades_runner(self):
        from scripts.run_spades import kmer_list
        from web.intake.submission_contract import kmer_text_valid

        for text in ("21", "21,33,127", "", "22", "129", "21,", "0", "21,32", "a", "1,3"):
            try:
                kmer_list(text)
                runner_ok = True
            except ValueError:
                runner_ok = False
            self.assertEqual(kmer_text_valid(text), runner_ok, text)

    def test_changing_the_contract_changes_validation_and_generated_js(self):
        import re

        from scripts.generate_frontend_assets import render_submission_contract_js
        from web.intake import submission_contract
        from web.intake.analysis_task_intake import AnalysisIntakeError, parse_sample_name

        stricter = r"[A-Z][A-Z0-9]{0,3}"
        with mock.patch.object(
            submission_contract, "SAMPLE_ID_PATTERN", stricter
        ), mock.patch.object(
            submission_contract, "SAMPLE_ID_RE", re.compile(stricter)
        ):
            self.assertIn(json.dumps(stricter), render_submission_contract_js())
            with self.assertRaises(AnalysisIntakeError):
                parse_sample_name("lowercase")
            self.assertEqual(parse_sample_name("AB1"), "AB1")

    def test_generated_js_is_committed_without_drift(self):
        from scripts.generate_frontend_assets import (
            render_fastq_pairing_js,
            render_submission_contract_js,
        )

        self.assertEqual(
            (STATIC / "submission_contract.js").read_text(encoding="utf-8"),
            render_submission_contract_js(),
        )
        self.assertEqual(
            (STATIC / "fastq_pairing.js").read_text(encoding="utf-8"),
            render_fastq_pairing_js(),
        )


@unittest.skipUnless(shutil.which("node"), "node not available")
class ContractInBrowserTests(unittest.TestCase):
    def test_browser_contract_matches_python(self):
        from web.intake.submission_contract import (
            BATCH_FIELDS,
            SAMPLE_ID_PATTERN,
            SAMPLE_PROFILE_FIELDS,
        )

        script = f"""
const fs = require('fs');
const vm = require('vm');
const sandbox = {{ window: {{}}, console }};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(STATIC / "submission_contract.js"))}, 'utf8'), sandbox);
const c = sandbox.window.SubmissionContract;
process.stdout.write(JSON.stringify({{
  pattern: c.SAMPLE_ID_PATTERN,
  fields: c.SAMPLE_PROFILE_FIELDS,
  batch: c.BATCH_FIELDS,
  ok: c.sampleIdValid("S1.a_b-2"),
  bad: c.sampleIdValid("-x"),
  long: c.sampleIdValid("a".repeat(65)),
}}));
"""
        out = json.loads(
            subprocess.run(
                ["node", "-e", script], check=True, capture_output=True, text=True
            ).stdout
        )
        self.assertEqual(out["pattern"], SAMPLE_ID_PATTERN)
        self.assertEqual(tuple(out["fields"]), SAMPLE_PROFILE_FIELDS)
        self.assertEqual(tuple(out["batch"]), BATCH_FIELDS)
        self.assertTrue(out["ok"])
        self.assertFalse(out["bad"])
        self.assertFalse(out["long"])


if __name__ == "__main__":
    unittest.main()
