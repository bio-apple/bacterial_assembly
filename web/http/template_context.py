"""Template context processor for shell navigation and status labels."""

from __future__ import annotations

from flask import Flask, request, session

from web.accounts.viewer import current_viewer
from web.read_models.job_serialize import JOB_STATUS_LABELS, STEP_STATE_LABELS


def register_template_context(app: Flask) -> None:
    @app.context_processor
    def analysis_module_context():
        modules = app.config["ANALYSIS_MODULES"]
        active_module_id = next(
            (module["id"] for module in modules if module["endpoint"] == request.endpoint),
            None,
        )
        username = session.get("username")
        return {
            "analysis_modules": modules,
            "active_module_id": active_module_id,
            "is_platform_admin": current_viewer().is_admin if username else False,
            "JOB_STATUS_LABELS": JOB_STATUS_LABELS,
            "STEP_STATE_LABELS": STEP_STATE_LABELS,
            "active_page": {
                "overview": "overview",
                "device_info": "device",
                "job_history": "history",
                "module_index": "modules",
                "dashboard": "dashboard",
                "job_page": "monitor",
                "job_report": "monitor",
                "admin_accounts": "admin",
                "change_password": "account",
            }.get(request.endpoint, "modules"),
        }
