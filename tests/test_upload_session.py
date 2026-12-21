"""Upload session lifecycle stays in intake; HTTP only translates errors."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from web.intake.upload_session import UploadSessionError, write_upload_chunk


class UploadSessionInterfaceTests(unittest.TestCase):
    def test_chunk_write_rejects_finished_upload(self):
        row = {
            "id": "11111111-1111-4111-8111-111111111111",
            "status": "completed",
            "chunk_count": 1,
            "size": 4,
            "chunk_size": 4,
        }
        with mock.patch(
            "web.intake.upload_session.load_owned_upload", return_value=row
        ):
            with self.assertRaises(UploadSessionError) as caught:
                write_upload_chunk(
                    owner="alice",
                    upload_id=row["id"],
                    index=0,
                    stream=None,
                    staging_root=Path("/tmp"),
                )
        self.assertEqual(caught.exception.code, "conflict")
        self.assertEqual(caught.exception.status, 409)

    def test_chunk_write_missing_upload_is_lookup_error(self):
        with mock.patch(
            "web.intake.upload_session.load_owned_upload", return_value=None
        ):
            with self.assertRaises(LookupError):
                write_upload_chunk(
                    owner="alice",
                    upload_id="11111111-1111-4111-8111-111111111111",
                    index=0,
                    stream=None,
                    staging_root=Path("/tmp"),
                )


if __name__ == "__main__":
    unittest.main()
