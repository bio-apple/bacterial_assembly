"""Keep the documentation index and status tables aligned with the tree and code."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from web.http.api_contract import JOB_STATUS_LABELS, UPLOAD_STATUS_LABELS
from web.tasks.task_lifecycle import ABANDON_BACKSTOP_SECONDS, LEASE_TTL_SECONDS

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
API_CONTRACT_DOC = ROOT / "docs" / "api_contract.md"
ARCHITECTURE_DOC = ROOT / "docs" / "architecture.md"
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
STATUS_ROW_RE = re.compile(r"^\| `([^`]+)` \| ([^|]+) \|$", re.M)


def markdown_links(path: Path) -> list[str]:
    links = []
    for target in LINK_RE.findall(path.read_text(encoding="utf-8")):
        if target.startswith(("http://", "https://", "#")):
            continue
        links.append(target.split("#", 1)[0])
    return links


def status_table(text: str, heading: str) -> dict[str, str]:
    start = text.index("## {}".format(heading))
    rest = text[start + 1 :]
    next_heading = rest.find("\n## ")
    block = rest if next_heading < 0 else rest[:next_heading]
    return {value: label.strip() for value, label in STATUS_ROW_RE.findall(block)}


class DocumentationIndexTests(unittest.TestCase):
    def test_readme_links_exist(self):
        missing = [
            target
            for target in markdown_links(README)
            if not (ROOT / target).exists()
        ]
        self.assertEqual(missing, [])

    def test_docs_directory_links_exist(self):
        missing = []
        for path in sorted((ROOT / "docs").glob("*.md")):
            for target in markdown_links(path):
                resolved = (path.parent / target).resolve()
                if not resolved.exists():
                    missing.append("{} -> {}".format(path.name, target))
        self.assertEqual(missing, [])


class DocumentationContractTests(unittest.TestCase):
    def test_api_contract_status_tables_match_code(self):
        text = API_CONTRACT_DOC.read_text(encoding="utf-8")
        self.assertEqual(status_table(text, "任务状态"), JOB_STATUS_LABELS)
        self.assertEqual(status_table(text, "上传状态"), UPLOAD_STATUS_LABELS)

    def test_architecture_records_current_lease_constants(self):
        text = ARCHITECTURE_DOC.read_text(encoding="utf-8")
        self.assertIn(str(LEASE_TTL_SECONDS), text)
        self.assertIn(str(ABANDON_BACKSTOP_SECONDS), text)
        self.assertIn("concurrency", text)


if __name__ == "__main__":
    unittest.main()
