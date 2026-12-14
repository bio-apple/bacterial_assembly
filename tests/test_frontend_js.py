"""Run the node:test suites under tests/js (upload client, row model, contract)."""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "node not available")
class FrontendJsTests(unittest.TestCase):
    def test_node_suites_pass(self):
        proc = subprocess.run(
            ["node", "--test", *map(str, sorted((ROOT / "tests" / "js").glob("*.test.js")))],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
