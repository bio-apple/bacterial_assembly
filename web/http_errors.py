"""Shared JSON error helpers for the workbench HTTP surface."""

from __future__ import annotations

import errno
import logging

from flask import g, has_request_context, jsonify, session

from web.api_contract import attach_meta
from web.errors import DISK_FULL, FASTQ_EMPTY, UPLOAD_FAILED
from web.notices import note_disk
from web.pg import DatabaseError, connection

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
