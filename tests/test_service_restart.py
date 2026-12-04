from __future__ import annotations

import subprocess
import unittest
from functools import wraps
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from flask import Blueprint, Flask, abort, get_flashed_messages, request, session


class ServiceRestartReadTests(unittest.TestCase):
    def test_active_job_guard_uses_cancellable_statuses_as_parameters(self):
        from web.cancel import CANCELLABLE_STATUSES
        from web.service_restart import has_active_jobs

        captured = {}

        class Cursor:
            def fetchone(self):
                return {"active": True}

        def fake_execute(_db, query, params):
            captured["query"] = query
            captured["params"] = params
            return Cursor()

        connection = lambda: mock.MagicMock(
            __enter__=mock.Mock(return_value=object()),
            __exit__=mock.Mock(return_value=False),
        )
        with mock.patch("web.service_restart.execute", side_effect=fake_execute):
            self.assertTrue(has_active_jobs(connection))

        self.assertIn("status = ANY(%s)", captured["query"])
        self.assertEqual(captured["params"], (list(CANCELLABLE_STATUSES),))
        self.assertNotIn("owner =", captured["query"])


class ServiceRestartCommandTests(unittest.TestCase):
    def test_calls_only_the_fixed_restart_helper_without_shell(self):
        from web.service_restart import RESTART_HELPER, request_service_restart

        with mock.patch("web.service_restart.subprocess.run") as run:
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
        for excluded in ("postgresql.service", "redis-server.service", "nginx.service"):
            self.assertNotIn(excluded, script)
        rejected = subprocess.run(
            ["/bin/sh", str(helper), "unexpected"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(rejected.returncode, 2)

    def test_reports_helper_failure(self):
        from web.service_restart import ServiceRestartError, request_service_restart

        with mock.patch(
            "web.service_restart.subprocess.run",
            side_effect=subprocess.CalledProcessError(1, ["sudo"]),
        ):
            with self.assertRaises(ServiceRestartError):
                request_service_restart()


class ServiceRestartRouteTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config["SECRET_KEY"] = "test-secret"

        def login_required(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                if not session.get("username"):
                    abort(401)
                return view(*args, **kwargs)

            return wrapped

        def require_csrf():
            supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
            if supplied != session.get("csrf_token") or not supplied:
                abort(400)

        hooks = SimpleNamespace(
            login_required=login_required,
            require_csrf=require_csrf,
            csrf_token=lambda: "test-csrf",
            connection=lambda: None,
        )
        blueprint = Blueprint("account_routes", __name__)
        from web.routes.accounts import register_routes

        register_routes(blueprint, hooks)
        app.register_blueprint(blueprint)

        def device_info():
            return " ".join(get_flashed_messages())

        app.add_url_rule("/device", endpoint="device_info", view_func=device_info)
        self.client = app.test_client()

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

    def test_active_jobs_block_restart(self):
        self._login_admin()
        with (
            mock.patch("web.routes.accounts.has_active_jobs", return_value=True),
            mock.patch("web.routes.accounts.request_service_restart") as restart,
        ):
            response = self.client.post(
                "/admin/services/restart",
                data={"csrf_token": "test-csrf"},
                follow_redirects=True,
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("服务未重启".encode(), response.data)
        restart.assert_not_called()

    def test_active_job_check_failure_fails_closed(self):
        self._login_admin()
        with (
            mock.patch(
                "web.routes.accounts.has_active_jobs",
                side_effect=RuntimeError("database unavailable"),
            ),
            mock.patch("web.routes.accounts.request_service_restart") as restart,
        ):
            response = self.client.post(
                "/admin/services/restart",
                data={"csrf_token": "test-csrf"},
                follow_redirects=True,
            )

        self.assertIn("无法确认活动任务状态".encode(), response.data)
        restart.assert_not_called()

    def test_idle_service_restart_is_scheduled_and_errors_are_not_hidden(self):
        from web.service_restart import ServiceRestartError

        self._login_admin()
        with (
            mock.patch("web.routes.accounts.has_active_jobs", return_value=False),
            mock.patch("web.routes.accounts.request_service_restart") as restart,
        ):
            accepted = self.client.post(
                "/admin/services/restart",
                data={"csrf_token": "test-csrf"},
                follow_redirects=True,
            )
        self.assertEqual(accepted.status_code, 200)
        self.assertIn("已提交重启请求".encode(), accepted.data)
        restart.assert_called_once()

        with (
            mock.patch("web.routes.accounts.has_active_jobs", return_value=False),
            mock.patch(
                "web.routes.accounts.request_service_restart",
                side_effect=ServiceRestartError,
            ),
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
