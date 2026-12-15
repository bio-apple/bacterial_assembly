"""Unit tests for account validation and PostgreSQL users import (when DATABASE_URL set)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from web.accounts.users_store import parse_users_json, validate_user_entry


class UsersValidationTests(unittest.TestCase):
    def test_accepts_scrypt_hash(self):
        username, password_hash = validate_user_entry(
            "lab.user", "scrypt:32768:8:1$salt$hash"
        )
        self.assertEqual(username, "lab.user")
        self.assertTrue(password_hash.startswith("scrypt:"))

    def test_rejects_bad_username(self):
        with self.assertRaises(RuntimeError):
            validate_user_entry("bad user", "scrypt:x")

    def test_rejects_plaintext_password(self):
        with self.assertRaises(RuntimeError):
            validate_user_entry("ok", "not-a-hash")

    def test_parse_users_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "users.json"
            path.write_text(
                json.dumps({"users": {"alice": "scrypt:32768:8:1$a$b"}}),
                encoding="utf-8",
            )
            users = parse_users_json(path)
            self.assertEqual(users["alice"], "scrypt:32768:8:1$a$b")


@unittest.skipUnless(
    os.environ.get("DATABASE_URL", "").strip(),
    "DATABASE_URL required for PostgreSQL users import",
)
class UsersPostgresTests(unittest.TestCase):
    def test_upsert_and_load(self):
        from web.migrate_pg import apply_migrations
        from web.accounts.users_store import load_users_map, upsert_users

        apply_migrations()
        written = upsert_users({"p0_test_user": "scrypt:32768:8:1$salt$hash"})
        self.assertEqual(written, 1)
        users = load_users_map()
        self.assertEqual(users.get("p0_test_user"), "scrypt:32768:8:1$salt$hash")


if __name__ == "__main__":
    unittest.main()
