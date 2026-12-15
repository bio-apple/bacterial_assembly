"""AST guardrails for the hybrid package layout.

Dependency direction:
  http → {tasks, intake, accounts, read_models} → infra
  read_models must not import tasks or intake
  infra must not import other business packages
  business packages must not import http (except api_contract/messages constants
  used as shared vocabulary — those live under http and are allowed as leaves)
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "web"

BUSINESS = frozenset({"tasks", "intake", "accounts", "read_models"})
FORBIDDEN_INFRA_TARGETS = BUSINESS | {"http"}
# read_models may not depend on write-side packages
FORBIDDEN_READ_TARGETS = frozenset({"tasks", "intake"})
# business packages should not import route/auth wiring
FORBIDDEN_BUSINESS_HTTP = frozenset(
    {
        "http.auth",
        "http.security",
        "http.errors",
        "http.bootstrap",
        "http.template_context",
        "http.routes",
        "http.path_fields",
        "http.upload_payload",
        "http.modules",
    }
)


def _imports_from(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("web."):
            found.add(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("web."):
                    found.add(alias.name)
    return found


def _package_of(module: str) -> str | None:
    parts = module.split(".")
    if len(parts) < 2 or parts[0] != "web":
        return None
    return parts[1]


class PackageBoundaryTests(unittest.TestCase):
    def test_infra_does_not_import_business_or_http(self):
        infra = ROOT / "infra"
        for path in infra.rglob("*.py"):
            for mod in _imports_from(path):
                pkg = _package_of(mod)
                self.assertNotIn(
                    pkg,
                    FORBIDDEN_INFRA_TARGETS,
                    f"{path.relative_to(ROOT)} imports {mod}",
                )

    def test_read_models_do_not_import_write_side(self):
        read_models = ROOT / "read_models"
        for path in read_models.rglob("*.py"):
            for mod in _imports_from(path):
                pkg = _package_of(mod)
                self.assertNotIn(
                    pkg,
                    FORBIDDEN_READ_TARGETS,
                    f"{path.relative_to(ROOT)} imports {mod}",
                )

    def test_business_packages_do_not_import_http_wiring(self):
        for pkg in BUSINESS:
            for path in (ROOT / pkg).rglob("*.py"):
                for mod in _imports_from(path):
                    for forbidden in FORBIDDEN_BUSINESS_HTTP:
                        self.assertFalse(
                            mod == f"web.{forbidden}"
                            or mod.startswith(f"web.{forbidden}."),
                            f"{path.relative_to(ROOT)} imports {mod}",
                        )

    def test_no_legacy_top_level_domain_modules(self):
        legacy = {
            "pg.py",
            "task_lifecycle.py",
            "job_list_read.py",
            "users_store.py",
            "analysis_task_intake.py",
            "http_errors.py",
            "viewer.py",
            "api_contract.py",
        }
        for name in legacy:
            self.assertFalse(
                (ROOT / name).exists(),
                f"legacy module still at web/{name}",
            )


if __name__ == "__main__":
    unittest.main()
