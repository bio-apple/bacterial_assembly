"""Upload session JSON for API responses (assembled from intake helpers)."""

from __future__ import annotations

from collections.abc import Mapping

from flask import current_app

from web.intake.upload_io import received_indexes, serialize_upload


def upload_payload(row: Mapping) -> dict:
    try:
        received = received_indexes(current_app.config["STAGING_ROOT"], row)
    except LookupError:
        received = []
    return serialize_upload(row, received)
