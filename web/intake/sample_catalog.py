"""Sample row create/reuse for analysis intake."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from web.infra.pg import execute
from web.intake.submission_contract import SAMPLE_PROFILE_FIELDS

_SAMPLE_PROFILE_COLUMNS = SAMPLE_PROFILE_FIELDS


def apply_sample_profile(db: Any, sample_id: str, profile: Mapping | None) -> None:
    """Fill only the fields present on this submission. Blank values stay as stored."""
    if not profile:
        return
    assignments = ", ".join(
        "{column} = COALESCE(%s, {column})".format(column=column)
        for column in _SAMPLE_PROFILE_COLUMNS
    )
    execute(
        db,
        "UPDATE samples SET {} WHERE id = %s".format(assignments),
        tuple(profile.get(column) for column in _SAMPLE_PROFILE_COLUMNS) + (sample_id,),
    )


def reuse_or_create_sample(
    db: Any, owner: str, name: str, profile: Mapping | None = None
) -> str:
    existing = execute(
        db,
        "SELECT id FROM samples WHERE owner = %s AND name = %s",
        (owner, name),
    ).fetchone()
    if existing:
        apply_sample_profile(db, existing["id"], profile)
        return existing["id"]
    sample_id = str(uuid.uuid4())
    # A concurrent insert hits UNIQUE (owner, name); DO NOTHING keeps the surrounding
    # PostgreSQL transaction usable (an IntegrityError would abort it).
    inserted = execute(
        db,
        "INSERT INTO samples (id, owner, name) VALUES (%s, %s, %s) "
        "ON CONFLICT (owner, name) DO NOTHING",
        (sample_id, owner, name),
    )
    if inserted.rowcount == 1:
        apply_sample_profile(db, sample_id, profile)
        return sample_id
    existing = execute(
        db,
        "SELECT id FROM samples WHERE owner = %s AND name = %s",
        (owner, name),
    ).fetchone()
    if existing is None:
        raise RuntimeError("Could not create or find sample {!r}".format(name))
    sample_id = existing["id"]
    apply_sample_profile(db, sample_id, profile)
    return sample_id


