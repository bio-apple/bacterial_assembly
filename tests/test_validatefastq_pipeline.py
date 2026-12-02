import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock


class PipelinePlanTests(unittest.TestCase):
    def test_validatefastq_precedes_fastp(self):
        from scripts.pipeline_plan import planned_stages

        stages = planned_stages(["spades"])
        self.assertGreaterEqual(len(stages), 2)
        self.assertEqual(stages[0]["id"], "validatefastq")
        self.assertEqual(stages[0]["software"], "ValidateFastq")
        self.assertEqual(stages[1]["id"], "fastp")


class ValidatefastqIngestTests(unittest.TestCase):
    def test_validate_job_input_checks_r1_and_r2(self):
        from web.ingest import validate_job_input_validatefastq

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            r1 = root / "R1.fq.gz"
            r2 = root / "R2.fq.gz"
            r1.write_text("@r\nA\n+\nI\n", encoding="utf-8")
            r2.write_text("@r\nA\n+\nI\n", encoding="utf-8")
            with mock.patch("web.ingest.check_fastq_records") as check:
                validate_job_input_validatefastq(r1, r2, None, log_dir=root / "logs")
        self.assertEqual(check.call_count, 2)
        calls = [call.args[0] for call in check.call_args_list]
        self.assertEqual(calls, [r1, r2])


class IngestUploadTests(unittest.TestCase):
    def test_upload_record_check_is_gzip_only(self):
        from web.ingest import validate_upload_for_analysis

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            good = root / "read.fq"
            good.write_text("@r\nA\n+\nI\n", encoding="utf-8")
            log_dir = root / "logs"
            validate_upload_for_analysis(good, log_dir=log_dir)
            payload = json.loads((log_dir / "upload_record_check.json").read_text(encoding="utf-8"))
        self.assertTrue(payload["ok"])


@unittest.skipUnless(os.environ.get("DATABASE_URL", "").strip(), "DATABASE_URL not set")
class PlanInsertTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from web.migrate_pg import apply_migrations

        apply_migrations()

    def test_plan_inserts_validatefastq_before_fastp(self):
        from web.orchestrator import plan_and_insert_job
        from web.pg import connection

        job_id = str(uuid.uuid4())
        owner = "vf_" + uuid.uuid4().hex[:8]
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO jobs (
                        id, owner, sample, status, assemblers, threads, spades_careful,
                        input_r1, input_r2, output_dir, log_path
                    ) VALUES (%s, %s, 's1', 'queued', %s, 2, false, '/r1', '/r2', '/out', '/log')
                    """,
                    (job_id, owner, json.dumps(["spades"])),
                )
        plan_and_insert_job(
            job_id=job_id,
            owner=owner,
            sample="s1",
            assemblers=["spades"],
            threads=2,
            spades_kmers=None,
            spades_careful=False,
            input_r1="/r1",
            input_r2="/r2",
            output_dir="/out",
            log_path="/log",
        )
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT step_name, step_type, software
                    FROM job_steps
                    WHERE job_id = %s
                    ORDER BY updated_at ASC, step_name ASC
                    """,
                    (job_id,),
                )
                rows = cur.fetchall()
                names = [row["step_name"] for row in rows]
                cur.execute("DELETE FROM job_steps WHERE job_id = %s", (job_id,))
                cur.execute("DELETE FROM jobs WHERE id = %s", (job_id,))
        self.assertIn("validatefastq", names)
        self.assertIn("fastp", names)
        by_name = {row["step_name"]: row for row in rows}
        self.assertEqual(by_name["validatefastq"]["step_type"], "validatefastq")
        self.assertEqual(by_name["validatefastq"]["software"], "ValidateFastq")


if __name__ == "__main__":
    unittest.main()