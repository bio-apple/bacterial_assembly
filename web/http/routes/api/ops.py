"""Admin-only operational metrics API."""

from __future__ import annotations

from flask import Blueprint, g, jsonify

from web.http.auth import platform_admin_required
from web.http.api_contract import attach_meta
from web.infra.pg import connection
from web.read_models.ops_read import build_ops_metrics


def register_routes(bp: Blueprint) -> None:
    @bp.get("/api/admin/metrics", endpoint="admin_metrics")
    @platform_admin_required
    def admin_metrics():
        payload = build_ops_metrics(connection)
        return jsonify(attach_meta(payload, getattr(g, "request_id", None)))
