"""Lab Fixed-Host Profile defaults (ADR-0003)."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("ASSEMBLY_WEB_AUTOCREATE", "0")

from werkzeug.middleware.proxy_fix import ProxyFix


class LabFixedHostAppDefaultsTests(unittest.TestCase):
    def test_http_defaults_skip_proxy_fix_and_insecure_cookies(self):
        from web.app import create_app

        with mock.patch.dict(
            os.environ,
            {
                "ASSEMBLY_WEB_AUTOCREATE": "0",
            },
            clear=False,
        ):
            os.environ.pop("ASSEMBLY_SESSION_COOKIE_SECURE", None)
            os.environ.pop("ASSEMBLY_TRUST_PROXY", None)
            app = create_app(
                {
                    "SECRET_KEY": "x" * 32,
                    "DATA_ROOT": "/tmp/bacterial-assembly-lab-profile-test",
                    "USERS": {"admin": {"password_hash": "x", "disabled": False}},
                    "TESTING": True,
                }
            )
        self.assertFalse(app.config["SESSION_COOKIE_SECURE"])
        self.assertFalse(app.config["TRUST_PROXY"])
        self.assertFalse(isinstance(app.wsgi_app, ProxyFix))

    def test_trust_proxy_enables_proxy_fix(self):
        from web.app import create_app

        app = create_app(
            {
                "SECRET_KEY": "x" * 32,
                "DATA_ROOT": "/tmp/bacterial-assembly-lab-profile-test",
                "USERS": {"admin": {"password_hash": "x", "disabled": False}},
                "TESTING": True,
                "TRUST_PROXY": True,
            }
        )
        self.assertTrue(isinstance(app.wsgi_app, ProxyFix))


class LabFixedHostUnitFilesTests(unittest.TestCase):
    def test_web_unit_binds_lan_without_reverse_proxy(self):
        root = Path(__file__).resolve().parents[1]
        web_unit = (root / "deploy/systemd/bacterial-web.service").read_text(
            encoding="utf-8"
        )
        install = (root / "deploy/install_host.sh").read_text(encoding="utf-8")
        env_example = (root / "deploy/assembly.env.example").read_text(encoding="utf-8")
        self.assertIn("--bind 0.0.0.0:8000", web_unit)
        self.assertIn("pg_isready", web_unit)
        self.assertIn("redis-cli ping", web_unit)
        self.assertNotIn("firewall-cmd", install)
        self.assertIn("configure_host.py", install)
        self.assertIn("ASSEMBLY_SESSION_COOKIE_SECURE=false", env_example)
        self.assertIn("ASSEMBLY_TRUST_PROXY=false", env_example)
        self.assertNotIn("CIDR", env_example)
        self.assertNotIn("ASSEMBLY_ALLOW", env_example)
        defaults = (root / "deploy/config/host-deployment.defaults.yaml").read_text(
            encoding="utf-8"
        )
        self.assertIn("profile: lab_fixed_host", defaults)
        self.assertIn("reverse_proxy_enabled: false", defaults)
        self.assertNotIn("nginx_enabled", defaults)
        self.assertNotIn("backup_dir", defaults)
        self.assertNotIn("timezone", defaults)
        self.assertFalse((root / "deploy/nginx").exists())


if __name__ == "__main__":
    unittest.main()
