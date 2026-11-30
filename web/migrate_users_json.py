"""Import accounts from users.json into PostgreSQL (ADR 0029)."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from web.migrate_pg import apply_migrations
from web.users_store import import_users_json, load_users_map


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--users",
        type=Path,
        default=None,
        help="Path to users.json (default: ASSEMBLY_USERS_FILE or /etc/bacterial-assembly/users.json)",
    )
    args = parser.parse_args(argv)
    path = args.users
    if path is None:
        raw = os.environ.get("ASSEMBLY_USERS_FILE", "").strip()
        path = Path(raw) if raw else Path("/etc/bacterial-assembly/users.json")
    apply_migrations()
    before = len(load_users_map())
    written = import_users_json(path)
    after = len(load_users_map())
    print(
        "users.json import complete: wrote={} accounts_before={} accounts_after={} file={}".format(
            written, before, after, path
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
