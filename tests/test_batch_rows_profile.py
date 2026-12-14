"""Contract tests for BatchRows 本批默认 / 行覆盖 merge (via Node)."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BATCH_ROWS_JS = ROOT / "web" / "static" / "batch_rows.js"
CONTRACT_JS = ROOT / "web" / "static" / "submission_contract.js"


@unittest.skipUnless(shutil.which("node"), "node not available")
class BatchRowsProfileMergeTests(unittest.TestCase):
    def _merge(self, defaults: dict, overrides: dict) -> dict:
        script = f"""
const fs = require('fs');
const vm = require('vm');
const sandbox = {{ window: {{}}, console }};
vm.createContext(sandbox);
for (const file of [{json.dumps(str(CONTRACT_JS))}, {json.dumps(str(BATCH_ROWS_JS))}]) {{
  vm.runInContext(fs.readFileSync(file, 'utf8'), sandbox);
}}
const out = sandbox.window.BatchRows.mergeInheritedProfile(
  {json.dumps(defaults)},
  {json.dumps(overrides)}
);
process.stdout.write(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            check=True,
            capture_output=True,
            text=True,
        )
        return json.loads(proc.stdout)

    def test_blank_override_inherits_default(self):
        merged = self._merge(
            {
                "display_name": "默认名",
                "species_name": "Escherichia coli",
                "batch_label": "RUN-1",
                "platform": "Illumina",
                "notes": "",
            },
            {
                "display_name": "",
                "species_name": "Klebsiella pneumoniae",
                "notes": "  ",
            },
        )
        self.assertEqual(merged["display_name"], "默认名")
        self.assertEqual(merged["species_name"], "Klebsiella pneumoniae")
        self.assertEqual(merged["batch_label"], "RUN-1")
        self.assertEqual(merged["platform"], "Illumina")
        self.assertNotIn("notes", merged)

    def test_shared_fields_ignore_override_object(self):
        merged = self._merge(
            {"batch_label": "A", "platform": "Illumina"},
            {"batch_label": "SHOULD_IGNORE", "platform": "SHOULD_IGNORE"},
        )
        self.assertEqual(merged["batch_label"], "A")
        self.assertEqual(merged["platform"], "Illumina")


if __name__ == "__main__":
    unittest.main()
