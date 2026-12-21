"""Upload session JSON for API responses (assembled from intake helpers)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from web.intake.upload_io import received_indexes, serialize_upload


def upload_payload(row: Mapping, staging_root: Path | str | None = None) -> dict:
    root = Path(staging_root) if staging_root is not None else _staging_root()
    try:
        received = received_indexes(root, row)
    except LookupError:
        received = []
    return serialize_upload(row, received)


def _staging_root() -> Path:
    from flask import current_app

    return Path(current_app.config["STAGING_ROOT"])
