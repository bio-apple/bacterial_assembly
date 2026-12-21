"""Chunked FASTQ upload HTTP handlers."""

from __future__ import annotations

import re
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request, session

from web.http.auth import login_required, require_csrf
from web.http.errors import fail, storage_error, upload_value_error
from web.http.messages import parameter_message
from web.http.path_fields import PATH_FIELDS
from web.intake.upload_access import load_owned_upload
from web.intake.upload_io import parse_byte_size, validated_fastq_name
from web.intake.upload_payload import upload_payload
from web.intake.upload_session import (
    UploadSessionError,
    complete_upload_session,
    create_upload_session,
    write_upload_chunk,
)


def register_routes(bp: Blueprint) -> None:

    @bp.post("/api/uploads", endpoint="create_upload")
    @login_required
    def create_upload():
        require_csrf()
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return fail("parameter_invalid", parameter_message("上传参数不正确。"), 400)
        if PATH_FIELDS.intersection(payload) or PATH_FIELDS.intersection(request.args):
            return fail("path_rejected", "不能通过请求指定服务器路径。", 400)
        filename = validated_fastq_name(payload.get("filename"))
        if filename is None:
            return fail(
                "fastq_invalid",
                "FASTQ 格式错误。文件名必须是 .fastq、.fq、.fastq.gz 或 .fq.gz，且不能包含路径。",
                400,
            )
        size = parse_byte_size(payload.get("size"))
        if size is None:
            return fail("fastq_invalid", "FASTQ 格式错误。文件是空的或大小不正确。", 400)
        role = payload.get("role")
        if role not in ("r1", "r2"):
            return fail("fastq_invalid", "FASTQ 格式错误。上传必须标明 R1 或 R2。", 400)
        try:
            upload = create_upload_session(
                owner=session["username"],
                role=role,
                filename=filename,
                size=size,
                chunk_size=current_app.config["UPLOAD_CHUNK_SIZE"],
                staging_root=Path(current_app.config["STAGING_ROOT"]),
            )
        except OSError as error:
            return storage_error(error, "Could not create upload staging directory")
        return jsonify(upload=upload), 201

    @bp.get("/api/uploads/<upload_id>", endpoint="upload_status")
    @login_required
    def upload_status(upload_id):
        row = load_owned_upload(upload_id, owner=session["username"])
        if row is None:
            return fail("not_found", "找不到对应的上传。", 404)
        return jsonify(
            upload=upload_payload(row, staging_root=current_app.config["STAGING_ROOT"])
        )

    @bp.put("/api/uploads/<upload_id>/chunks/<int:index>", endpoint="upload_chunk")
    @login_required
    def upload_chunk(upload_id, index):
        require_csrf()
        if PATH_FIELDS.intersection(request.args):
            return fail("path_rejected", "不能通过请求指定服务器路径。", 400)
        try:
            upload, skipped = write_upload_chunk(
                owner=session["username"],
                upload_id=upload_id,
                index=index,
                stream=request.stream,
                staging_root=Path(current_app.config["STAGING_ROOT"]),
            )
        except LookupError:
            return fail("not_found", "找不到对应的上传。", 404)
        except UploadSessionError as error:
            return fail(error.code, error.message, error.status)
        except ValueError as error:
            return upload_value_error(error)
        except OSError as error:
            return storage_error(error, "Could not store upload chunk")
        return jsonify(upload=upload, skipped=skipped)

    @bp.post("/api/uploads/<upload_id>/complete", endpoint="complete_upload")
    @login_required
    def complete_upload(upload_id):
        require_csrf()
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return fail("parameter_invalid", parameter_message("上传参数不正确。"), 400)
        if PATH_FIELDS.intersection(payload) or PATH_FIELDS.intersection(request.args):
            return fail("path_rejected", "不能通过请求指定服务器路径。", 400)
        supplied = payload.get("sha256")
        if not isinstance(supplied, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", supplied):
            return fail("checksum_mismatch", "SHA-256 校验不一致。", 400)
        supplied = supplied.lower()
        try:
            upload = complete_upload_session(
                owner=session["username"],
                upload_id=upload_id,
                sha256=supplied,
                staging_root=Path(current_app.config["STAGING_ROOT"]),
                validated_root=Path(current_app.config["UPLOAD_VALIDATED"]),
                temp_root=Path(current_app.config["TEMP_ROOT"]),
            )
        except LookupError:
            return fail("not_found", "找不到对应的上传。", 404)
        except UploadSessionError as error:
            return fail(error.code, error.message, error.status)
        except ValueError as error:
            if str(error) in (
                "上传已结束，不能再写入分片。",
                "path is outside the data root",
            ):
                raise
            return upload_value_error(error)
        except OSError as error:
            return storage_error(error, "Could not assemble upload")
        return jsonify(upload=upload)

    @bp.post("/api/pairing/infer", endpoint="infer_pairing")
    @login_required
    def infer_pairing():
        """Filename 配对推断 seam — rules live in web.intake.fastq_pairing."""
        require_csrf()
        from web.intake.fastq_pairing import infer_pairs

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return fail("parameter_invalid", parameter_message("上传参数不正确。"), 400)
        names = payload.get("filenames")
        if not isinstance(names, list) or not all(isinstance(item, str) for item in names):
            return fail("parameter_invalid", parameter_message("文件名列表不正确。"), 400)
        if len(names) > 500:
            return fail("parameter_invalid", parameter_message("一次拖入的文件过多。"), 400)
        result = infer_pairs(names)
        return jsonify(
            pairs=[
                {
                    "sample_id": pair.sample_id,
                    "stem": pair.stem,
                    "r1_name": pair.r1_name,
                    "r2_name": pair.r2_name,
                }
                for pair in result.pairs
            ],
            unpaired=list(result.unpaired),
            ambiguous=list(result.ambiguous),
        )
