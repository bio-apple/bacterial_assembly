"""Tests for centralized host deployment configuration (ADR-0004)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import yaml

from deploy.lib.host_config import (
    HostConfigError,
    deep_merge,
    fill_missing_defaults,
    load_merged_config,
    parse_env_file,
    render_all_units,
    validate_config,
    write_env_file,
    write_site_config_if_missing,
)


class HostConfigMergeTests(unittest.TestCase):
    def test_defaults_validate(self):
        data = load_merged_config()
        self.assertEqual(data["deployment"]["profile"], "lab_fixed_host")
        self.assertEqual(data["web"]["port"], 8000)
        self.assertEqual(data["workers"]["qc"]["concurrency"], 1)

    def test_site_overlay_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "host-deployment.yaml"
            site.write_text("web:\n  port: 8080\n", encoding="utf-8")
            data = load_merged_config(site_config=site)
            self.assertEqual(data["web"]["port"], 8080)

    def test_unknown_field_rejected(self):
        data = load_merged_config()
        data = deep_merge(data, {"web": {"mystery": 1}})
        with self.assertRaises(HostConfigError):
            validate_config(data)

    def test_concurrency_gt_one_rejected(self):
        data = load_merged_config()
        data["workers"]["qc"]["concurrency"] = 2
        with self.assertRaises(HostConfigError) as ctx:
            validate_config(data)
        self.assertIn("concurrency", str(ctx.exception).lower())

    def test_missing_required_rejected(self):
        data = load_merged_config()
        del data["postgresql"]["database"]
        with self.assertRaises(HostConfigError):
            validate_config(data)

    def test_invalid_port_rejected(self):
        data = load_merged_config()
        data["web"]["port"] = 70000
        with self.assertRaises(HostConfigError):
            validate_config(data)


class HostConfigEnvAndUnitsTests(unittest.TestCase):
    def test_write_env_preserves_secrets(self):
        data = load_merged_config()
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / "assembly.env"
            env_path.write_text(
                "ASSEMBLY_WEB_SECRET=secretsecretsecretsecretsecret12\n"
                "DATABASE_URL=postgresql://assembly:realpass@127.0.0.1:5432/assembly\n"
                "REDIS_URL=redis://127.0.0.1:6379/0\n",
                encoding="utf-8",
            )
            write_env_file(env_path, data, create=False)
            parsed = parse_env_file(env_path)
            self.assertEqual(
                parsed["ASSEMBLY_WEB_SECRET"], "secretsecretsecretsecretsecret12"
            )
            self.assertIn("realpass", parsed["DATABASE_URL"])
            self.assertEqual(parsed["ASSEMBLY_SESSION_COOKIE_SECURE"], "false")
            self.assertEqual(parsed["ASSEMBLY_DATA_ROOT"], data["paths"]["data_dir"])

    def test_site_init_and_upgrade(self):
        data = load_merged_config()
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "host-deployment.yaml"
            self.assertTrue(write_site_config_if_missing(site, data))
            self.assertFalse(write_site_config_if_missing(site, data))
            # Strip to profile-only then fill missing top-level blocks
            site.write_text("deployment:\n  profile: lab_fixed_host\n", encoding="utf-8")
            added = fill_missing_defaults(site, data)
            self.assertIn("paths", added)
            self.assertIn("web", added)
            site_data = yaml.safe_load(site.read_text(encoding="utf-8"))
            self.assertIn("data_dir", site_data["paths"])
            again = load_merged_config(site_config=site)
            self.assertEqual(again["web"]["port"], 8000)

    def test_render_units_use_bind(self):
        data = load_merged_config()
        units = render_all_units(data)
        self.assertIn("--bind 0.0.0.0:8000", units["bacterial-web.service"])
        self.assertIn("User=bacterial", units["bacterial-worker-qc.service"])
        self.assertNotIn("nginx", units["bacterial-web.service"].lower())


class InstallScriptGuardTests(unittest.TestCase):
    def test_install_host_has_no_firewall_or_nginx_install(self):
        text = Path("deploy/install_host.sh").read_text(encoding="utf-8")
        self.assertNotIn("install_nginx", text)
        self.assertNotIn("firewall-cmd", text)
        self.assertNotIn("\nufw ", text)
        self.assertNotIn("iptables", text)
        self.assertIn("configure_host.py", text)
        self.assertIn("nginx", text.lower())  # mentioned as not installed


if __name__ == "__main__":
    unittest.main()
