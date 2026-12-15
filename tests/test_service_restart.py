from __future__ import annotations

import os

import subprocess
import tempfile
import unittest
from functools import wraps
from pathlib import Path
from unittest import mock

os.environ.setdefault("ASSEMBLY_WEB_AUTOCREATE", "0")

from flask import Blueprint, Flask, abort, get_flashed_messages, request, session


class ServiceRestartCommandTests(unittest.TestCase):
    def test_calls_only_the_fixed_restart_helper_without_shell(self):
        from web.accounts.service_restart import RESTART_HELPER, request_service_restart

        with mock.patch("web.accounts.service_restart.subprocess.run") as run:
            request_service_restart()

        run.assert_called_once_with(
            ["/usr/bin/sudo", "-n", RESTART_HELPER],
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )

    def test_root_helper_has_fixed_application_units_and_rejects_arguments(self):
        helper = Path(__file__).resolve().parents[1] / "deploy" / "restart-application-services"
        script = helper.read_text(encoding="utf-8")
        for unit in (
            "bacterial-web.service",
            "bacterial-worker-qc.service",
            "bacterial-worker-assembly.service",
        ):
            self.assertIn(unit, script)
        for excluded in ("postgresql.service", "redis-server.service", "docker.service"):
            self.assertNotIn(excluded, script)
        rejected = subprocess.run(
            ["/bin/sh", str(helper), "unexpected"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(rejected.returncode, 2)

    def test_reports_helper_failure(self):
        from web.accounts.service_restart import ServiceRestartError, request_service_restart

        with mock.patch(
            "web.accounts.service_restart.subprocess.run",
            side_effect=subprocess.CalledProcessError(1, ["sudo"]),
        ):
            with self.assertRaises(ServiceRestartError):
                request_service_restart()


class ServiceRestartRouteTests(unittest.TestCase):
    def setUp(self):
        from web.app import create_app

        self._tmp = tempfile.TemporaryDirectory()
        self._old_tempdir = tempfile.tempdir
        self.app = create_app(
            {
                "SECRET_KEY": "x" * 32,
                "USERS": {"admin": "hash", "alice": "hash"},
                "DATA_ROOT": self._tmp.name,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        tempfile.tempdir = self._old_tempdir
        self._tmp.cleanup()

    def _login_admin(self):
        with self.client.session_transaction() as state:
            state["username"] = "admin"
            state["csrf_token"] = "test-csrf"

    def test_only_admin_with_csrf_can_request_restart(self):
        with self.client.session_transaction() as state:
            state["username"] = "alice"
            state["csrf_token"] = "test-csrf"
        denied = self.client.post(
            "/admin/services/restart",
            data={"csrf_token": "test-csrf"},
        )
        self.assertEqual(denied.status_code, 404)

        self._login_admin()
        bad_csrf = self.client.post("/admin/services/restart")
        self.assertEqual(bad_csrf.status_code, 400)

    def test_service_restart_is_scheduled_with_active_jobs_and_errors_are_not_hidden(self):
        from web.accounts.service_restart import ServiceRestartError

        self._login_admin()
        with mock.patch("web.http.routes.pages.accounts.request_service_restart") as restart:
            accepted = self.client.post(
                "/admin/services/restart",
                data={"csrf_token": "test-csrf"},
                follow_redirects=True,
            )
        self.assertEqual(accepted.status_code, 200)
        self.assertIn("已提交重启请求".encode(), accepted.data)
        self.assertIn("断点续跑".encode(), accepted.data)
        restart.assert_called_once()

        with mock.patch(
            "web.http.routes.pages.accounts.request_service_restart",
            side_effect=ServiceRestartError,
        ):
            rejected = self.client.post(
                "/admin/services/restart",
                data={"csrf_token": "test-csrf"},
                follow_redirects=True,
            )
        self.assertEqual(rejected.status_code, 200)
        self.assertIn("请求未能提交".encode(), rejected.data)


class DeviceRestartPanelTests(unittest.TestCase):
    def test_panel_and_confirm_dialog_are_admin_only(self):
        app = Flask(
            __name__,
            template_folder=str(Path(__file__).resolve().parents[1] / "web" / "templates"),
            static_folder=str(Path(__file__).resolve().parents[1] / "web" / "static"),
        )
        endpoints = (
            "overview", "dashboard", "device_info", "module_index", "job_history",
            "admin_accounts", "change_password", "logout", "restart_application_services",
            "factory_reset",
        )
        for endpoint in endpoints:
            app.add_url_rule("/{}".format(endpoint), endpoint=endpoint, view_func=lambda: "")

        context = {
            "username": "admin",
            "csrf_token": "token",
            "host": {
                "cpu": {"ok": False},
                "memory": {"ok": False},
                "disk": {"ok": False},
            },
            "deploy_dirs": [],
            "is_platform_admin": True,
            "active_page": "device",
            "analysis_modules": [],
            "active_module_id": None,
        }
        with app.test_request_context("/device"):
            from flask import render_template

            admin_page = render_template("device.html", **context)
            user_page = render_template(
                "device.html",
                **{**context, "is_platform_admin": False, "username": "alice"},
            )

        self.assertIn('action="/restart_application_services"', admin_page)
        self.assertIn("confirm_dialog.js", admin_page)
        self.assertNotIn('action="/restart_application_services"', user_page)
        self.assertIn("本机", user_page)


if __name__ == "__main__":
    unittest.main()
