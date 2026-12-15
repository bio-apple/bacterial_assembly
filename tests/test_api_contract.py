"""API contract helpers and /api JSON errors."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("ASSEMBLY_WEB_AUTOCREATE", "0")

from web.http import api_contract
from web.http.api_contract import FINISHED_JOB_STATUSES as FINISHED_STATUSES, JOB_STATUS_LABELS, JOB_STATUSES


class ContractConstantsTests(unittest.TestCase):
    def test_job_statuses_match_serialize_reexport(self):
        self.assertEqual(tuple(api_contract.JOB_STATUSES), tuple(JOB_STATUSES))
        self.assertEqual(api_contract.JOB_STATUS_LABELS["partial_success"], "部分完成")
        self.assertIn("partial_success", FINISHED_STATUSES)

    def test_partial_success_not_labeled_failure(self):
        self.assertNotEqual(JOB_STATUS_LABELS["partial_success"], JOB_STATUS_LABELS["failed"])

    def test_upload_and_error_tables_nonempty(self):
        self.assertIn("consumed", api_contract.UPLOAD_STATUSES)
        self.assertIn("authentication_required", api_contract.ERROR_CODES)

    def test_request_id_normalize(self):
        self.assertIsNone(api_contract.normalize_request_id("bad id"))
        self.assertEqual(
            api_contract.normalize_request_id("client-req-0001"),
            "client-req-0001",
        )


class ApiJsonErrorTests(unittest.TestCase):
    def setUp(self):
        from web.app import create_app
        from werkzeug.security import generate_password_hash

        self._saved_database_url = os.environ.pop("DATABASE_URL", None)
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key-not-for-production-32bytes",
                "DATA_ROOT": "/tmp/ba-api-contract-test",
                "USERS": {"u": generate_password_hash("pw-pw-pw-pw", method="scrypt")},
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        if self._saved_database_url is not None:
            os.environ["DATABASE_URL"] = self._saved_database_url
        elif "DATABASE_URL" in os.environ:
            os.environ.pop("DATABASE_URL")

    def test_api_abort_returns_json(self):
        # Unauthenticated API should be JSON 401 from login_required, not HTML
        response = self.client.get("/api/jobs/00000000-0000-0000-0000-000000000000")
        self.assertEqual(response.status_code, 401)
        payload = response.get_json()
        self.assertEqual(payload["code"], "authentication_required")
        self.assertIn("meta", payload)
        self.assertIn("request_id", payload["meta"])
        self.assertTrue(response.headers.get("X-Request-Id"))

    def test_x_request_id_echo(self):
        response = self.client.get(
            "/api/jobs/00000000-0000-0000-0000-000000000000",
            headers={"X-Request-Id": "client-trace-abc123"},
        )
        self.assertEqual(response.headers.get("X-Request-Id"), "client-trace-abc123")
        self.assertEqual(response.get_json()["meta"]["request_id"], "client-trace-abc123")

    def test_pairing_infer_endpoint(self):
        with self.client.session_transaction() as sess:
            sess["username"] = "u"
            sess["csrf_token"] = "test-csrf"
        response = self.client.post(
            "/api/pairing/infer",
            json={
                "filenames": [
                    "A_S1_L001_R1_001.fastq.gz",
                    "A_S1_L001_R2_001.fastq.gz",
                    "lonely_R1.fq.gz",
                ]
            },
            headers={"X-CSRF-Token": "test-csrf"},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload["pairs"]), 1)
        self.assertEqual(payload["pairs"][0]["sample_id"], "A_S1_L001")
        self.assertIn("lonely_R1.fq.gz", payload["unpaired"])


if __name__ == "__main__":
    unittest.main()
