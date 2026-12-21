"""Shared JSON error helpers for the workbench HTTP surface."""

from __future__ import annotations

import errno
import logging

from flask import g, has_request_context, jsonify, session
from werkzeug.exceptions import HTTPException

from web.http.api_contract import attach_meta
from web.http.messages import DISK_FULL, FASTQ_EMPTY, INTERNAL, UPLOAD_FAILED
from web.accounts.notices import note_disk
from web.infra.pg import DatabaseError, connection

logger = logging.getLogger(__name__)


def fail(code: str, message: str, status: int):
    payload = {"code": code, "message": message, "error": message}
    if has_request_context():
        payload = attach_meta(payload, getattr(g, "request_id", None))
    return jsonify(payload), status


def storage_error(error: OSError, log_message: str):
    logger.exception(log_message)
    if error.errno == errno.ENOSPC:
        owner = session.get("username")
        if owner:
            try:
                with connection() as db:
                    note_disk(db, owner)
            except DatabaseError:
                logger.exception("Could not record disk notice")
        return fail("disk_full", DISK_FULL, 507)
    return fail("upload_failed", UPLOAD_FAILED, 507)


def upload_value_error(error: ValueError):
    text = str(error)
    if "不能开始分析" in text:
        return fail("upload_incomplete", text, 400)
    if "分片" in text:
        return fail("upload_failed", "文件上传错误。{}".format(text), 400)
    if any(
        phrase in text
        for phrase in ("记录无法通过检查", "数量不一致", "read 编号", "gzip")
    ):
        return fail("fastq_invalid", text, 400)
    if "empty" in text.lower() or "FASTQ" in text:
        return fail("fastq_invalid", FASTQ_EMPTY, 400)
    return fail("upload_invalid", text, 400)


def public_server_error():
    from flask import render_template, request

    if request.path.startswith("/api/"):
        return fail("internal_error", INTERNAL, 500)
    return render_template("error.html", message=INTERNAL), 500


def register_error_handlers(app) -> None:
    @app.errorhandler(413)
    def request_too_large(_error):
        return fail("upload_failed", "文件上传错误。上传超过了服务器允许的大小。", 413)

    @app.errorhandler(HTTPException)
    def http_exception(error: HTTPException):
        from flask import request

        if request.path.startswith("/api/"):
            code = {
                400: "parameter_invalid",
                401: "authentication_required",
                403: "authentication_required",
                404: "not_found",
                409: "conflict",
                413: "upload_failed",
                503: "resource_unavailable",
            }.get(error.code or 500, "internal_error")
            message = error.description or error.name or "请求失败。"
            return fail(code, str(message), int(error.code or 500))
        if error.code == 404:
            from flask import render_template

            return (
                render_template(
                    "error.html",
                    title="页面不存在",
                    message="页面不存在。请返回首页或任务列表。",
                ),
                404,
            )
        return error

    @app.errorhandler(500)
    def internal_server_error(error):
        original = getattr(error, "original_exception", None)
        app.logger.error("Request failed", exc_info=original or error)
        return public_server_error()

    @app.errorhandler(Exception)
    def unhandled_error(error):
        if isinstance(error, HTTPException):
            return http_exception(error)
        app.logger.exception("Unhandled request error")
        return public_server_error()
