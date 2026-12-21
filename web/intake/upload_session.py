"""Upload session lifecycle: create, chunk, complete, and fail."""

from __future__ import annotations

import hmac
import shutil
import uuid
from collections.abc import Mapping
from pathlib import Path

from web.http.messages import FASTQ_RECORDS
from web.infra.pg import DatabaseError, connection, execute
from web.infra.storage_paths import is_inside, relocate_file
from web.intake.fastq_check import FastqRecordError
from web.intake.ingest import validate_upload_for_analysis
from web.intake.upload_access import load_owned_upload
from web.intake.upload_io import (
    assemble_upload,
    chunk_byte_length,
    fastq_extension,
    received_indexes,
    serialize_upload,
    session_directory,
    write_exact_stream,
)
from web.intake.upload_payload import upload_payload


class UploadSessionError(Exception):
    """Domain failure during an upload session; HTTP adapters map code / status."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class UploadSessionFault(Exception):
    """Complete-path failure that stays an unhandled 500, matching prior behavior."""


def create_upload_session(
    *,
    owner: str,
    role: str,
    filename: str,
    size: int,
    chunk_size: int,
    staging_root: Path,
) -> dict:
    chunk_count = (size + chunk_size - 1) // chunk_size
    upload_id = str(uuid.uuid4())
    directory = session_directory(staging_root, upload_id)
    directory.mkdir(parents=True)
    (directory / "chunks").mkdir()
    try:
        with connection() as db:
            execute(
                db,
                "INSERT INTO uploads (id, owner, role, filename, size, chunk_size, "
                "chunk_count, status) VALUES (%s, %s, %s, %s, %s, %s, %s, 'pending')",
                (
                    upload_id,
                    owner,
                    role,
                    filename,
                    size,
                    chunk_size,
                    chunk_count,
                ),
            )
    except DatabaseError:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    row = load_owned_upload(upload_id, owner=owner)
    return upload_payload(row, staging_root=staging_root)


def write_upload_chunk(
    *,
    owner: str,
    upload_id: str,
    index: int,
    stream,
    staging_root: Path,
) -> tuple[dict, bool]:
    row = load_owned_upload(upload_id, owner=owner)
    if row is None:
        raise LookupError("找不到对应的上传。")
    if row["status"] in ("completed", "consumed"):
        raise UploadSessionError("conflict", "上传已结束，不能再写入分片。", 409)
    if index < 0 or index >= row["chunk_count"]:
        raise UploadSessionError(
            "upload_failed",
            "文件上传错误。分片序号超出范围。",
            400,
        )
    expected = chunk_byte_length(row["size"], row["chunk_size"], index, row["chunk_count"])
    chunk_dir = session_directory(staging_root, row["id"]) / "chunks"
    chunk_dir.mkdir(parents=True, exist_ok=True)
    destination = chunk_dir / "{:08d}".format(index)
    if not is_inside(chunk_dir, destination):
        raise UploadSessionError("path_rejected", "不能通过请求指定服务器路径。", 400)
    skipped = destination.is_file() and destination.stat().st_size == expected
    if not skipped:
        write_exact_stream(stream, destination, expected)
    received = received_indexes(staging_root, row)
    status = "uploading" if received else row["status"]
    with connection() as db:
        execute(
            db,
            "UPDATE uploads SET status = %s, "
            "updated_at = NOW() "
            "WHERE id = %s AND owner = %s AND status IN ('pending', 'uploading', 'failed')",
            (status, row["id"], owner),
        )
    updated = load_owned_upload(row["id"], owner=owner)
    return serialize_upload(updated, received), skipped


def complete_upload_session(
    *,
    owner: str,
    upload_id: str,
    sha256: str,
    staging_root: Path,
    validated_root: Path,
    temp_root: Path,
) -> dict:
    row = load_owned_upload(upload_id, owner=owner)
    if row is None:
        raise LookupError("找不到对应的上传。")
    if row["status"] == "consumed":
        raise UploadSessionError("conflict", "上传已结束，不能再写入分片。", 409)
    if row["status"] == "completed":
        if row["sha256"] == sha256:
            return upload_payload(row, staging_root=staging_root)
        raise UploadSessionError("checksum_mismatch", "SHA-256 校验不一致。", 400)
    directory = session_directory(staging_root, row["id"])
    extension = fastq_extension(row["filename"])
    staged = directory / ("read" + extension)
    if not is_inside(directory, staged):
        raise UploadSessionError("path_rejected", "不能通过请求指定服务器路径。", 400)
    digest = assemble_upload(
        directory / "chunks",
        row["size"],
        row["chunk_size"],
        row["chunk_count"],
        staged,
    )
    if not hmac.compare_digest(digest, sha256):
        _fail_upload(row, owner, staged)
        raise UploadSessionError("checksum_mismatch", "SHA-256 校验不一致。", 400)
    try:
        validate_upload_for_analysis(
            staged,
            log_dir=temp_root / "fastq-checks" / row["id"],
        )
    except FastqRecordError as error:
        _fail_upload(row, owner, staged)
        message = str(error).strip() or FASTQ_RECORDS
        raise UploadSessionError("fastq_invalid", message, 400) from error
    validated_dir = Path(validated_root) / directory.name
    destination = validated_dir / staged.name
    try:
        if not is_inside(validated_root, destination):
            raise UploadSessionFault("path is outside the data root")
        relocate_file(staged, destination)
    except OSError:
        staged.unlink(missing_ok=True)
        raise
    try:
        with connection() as db:
            cursor = execute(
                db,
                "UPDATE uploads SET status = 'completed', sha256 = %s, assembled_path = %s, "
                "updated_at = NOW() "
                "WHERE id = %s AND owner = %s AND status IN ('pending', 'uploading', 'failed')",
                (digest, str(destination), row["id"], owner),
            )
            if cursor.rowcount != 1:
                raise UploadSessionFault("上传已结束，不能再写入分片。")
    except (DatabaseError, UploadSessionFault):
        destination.unlink(missing_ok=True)
        raise
    shutil.rmtree(directory / "chunks", ignore_errors=True)
    try:
        directory.rmdir()
    except OSError:
        pass
    updated = load_owned_upload(row["id"], owner=owner)
    return serialize_upload(updated, [])


def _fail_upload(row: Mapping, owner: str, staged: Path) -> None:
    staged.unlink(missing_ok=True)
    with connection() as db:
        execute(
            db,
            "UPDATE uploads SET status = 'failed', sha256 = NULL, assembled_path = NULL, "
            "updated_at = NOW() "
            "WHERE id = %s AND owner = %s",
            (row["id"], owner),
        )
