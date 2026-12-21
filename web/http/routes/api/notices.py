"""Owner-scoped notice list and mark-read API."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, session, url_for

from web.accounts.notices import list_owner_notices, mark_owner_notices_read, unread_count
from web.http.auth import login_required, require_csrf
from web.infra.pg import connection


def register_routes(bp: Blueprint) -> None:
    def notice_href(job_id: str | None) -> str:
        if job_id and "job_page" in current_app.view_functions:
            return url_for("job_page", job_id=job_id)
        return url_for("job_history")

    @bp.get("/api/notices")
    @login_required
    def list_notices():
        owner = session["username"]
        with connection() as db:
            rows = list_owner_notices(db, owner)
            unread = unread_count(db, owner)
        return jsonify(
            unread=unread,
            notices=[
                {
                    "id": row["id"],
                    "job_id": row["job_id"],
                    "kind": row["kind"],
                    "message": row["message"],
                    "created_at": row["created_at"],
                    "read": row["read_at"] is not None,
                    "href": notice_href(row["job_id"]),
                }
                for row in rows
            ],
        )

    @bp.post("/api/notices/read")
    @login_required
    def read_notices():
        require_csrf()
        with connection() as db:
            mark_owner_notices_read(db, session["username"])
        return jsonify(ok=True)
