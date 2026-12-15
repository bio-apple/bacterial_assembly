"""Request ID, security headers, CSP, and JSON meta injection."""

from __future__ import annotations

from flask import Flask, g, jsonify, request


def register_security(app: Flask) -> None:
    @app.before_request
    def bind_request_id():
        from web.http.api_contract import new_request_id, normalize_request_id

        incoming = normalize_request_id(request.headers.get("X-Request-Id"))
        g.request_id = incoming or new_request_id()

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        request_id = getattr(g, "request_id", None)
        if request_id:
            response.headers["X-Request-Id"] = request_id
        if app.config.get("SESSION_COOKIE_SECURE"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if response.headers.pop("X-Fastp-Report", None) == "1":
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            )
        else:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self'; script-src 'self'; "
                "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
                "base-uri 'self'; form-action 'self'; object-src 'none'"
            )
        response.headers["Cache-Control"] = "no-store"
        if (
            request_id
            and request.path.startswith("/api/")
            and response.mimetype == "application/json"
            and not response.direct_passthrough
        ):
            try:
                payload = response.get_json(silent=True)
            except Exception:
                payload = None
            if isinstance(payload, dict) and (
                not isinstance(payload.get("meta"), dict)
                or "request_id" not in payload["meta"]
            ):
                from web.http.api_contract import attach_meta

                response.set_data(jsonify(attach_meta(payload, request_id)).get_data())
        return response
