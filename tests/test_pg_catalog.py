"""Real-PostgreSQL integration tests for the catalog / cancel path (ADR 0029).

These are integration tests against an actual PostgreSQL server (no SQLite, no mocked
database). They are skipped unless DATABASE_URL is set. Use a throwaway database:

    docker run -d --name ba-test-pg -e POSTGRES_PASSWORD=testpw -e POSTGRES_DB=ba_test \
        -p 127.0.0.1:55432:5432 postgres:16
    DATABASE_URL=postgresql://postgres:testpw@127.0.0.1:55432/ba_test \
        PYTHONPATH=. python -m unittest discover -s tests -p 'test_pg_catalog.py'

Every test uses a unique owner and removes its own rows afterwards.
"""

import json
import os
import re
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

os.environ["ASSEMBLY_WEB_AUTOCREATE"] = "0"

# create_app() repoints tempfile.tempdir at its data root; keep a stable base.
_PROCESS_TEMP = tempfile.gettempdir()

if not os.environ.get("DATABASE_URL", "").strip():
    raise unittest.SkipTest("DATABASE_URL is not set; PostgreSQL integration tests skipped")

from werkzeug.security import generate_password_hash

from web import cancel, pg
from web.analysis_task_intake import (
    insert_new_job_catalog,
    insert_rerun_job_catalog,
    reuse_or_create_sample,
)
from web.pg import IntegrityError, connection, execute
from web.job_serialize import serialize_job
from web.job_submit import compensate_failed_enqueue
from web.migrate_pg import apply_migrations
from web.orchestrator import plan_and_insert_job


def setUpModule():
    apply_migrations()


class PgCatalogBase(unittest.TestCase):
    def setUp(self):
        self.owner = "owner_" + uuid.uuid4().hex[:12]
        self.tmp = tempfile.TemporaryDirectory(dir=_PROCESS_TEMP)
        self.root = Path(self.tmp.name)

    def tearDown(self):
        with pg.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM notices WHERE owner = %s", (self.owner,))
                cur.execute("DELETE FROM jobs WHERE owner = %s", (self.owner,))
                cur.execute("DELETE FROM sequencing_batches WHERE owner = %s", (self.owner,))
                cur.execute("DELETE FROM samples WHERE owner = %s", (self.owner,))
                cur.execute("DELETE FROM uploads WHERE owner = %s", (self.owner,))
        self.tmp.cleanup()

    def new_job(self, *, sample="isolate_1", assemblers=("spades", "megahit"), plan=True):
        job_id = str(uuid.uuid4())
        job_dir = self.root / job_id
        paths = (job_dir / "input" / "R1.fastq.gz", job_dir / "input" / "R2.fastq.gz")
        with connection() as db:
            insert_new_job_catalog(
                db,
                owner=self.owner,
                sample=sample,
                job_id=job_id,
                assembler_list=list(assemblers),
                threads=2,
                kmers_text=None,
                spades_careful=True,
                input_paths=paths,
                output_dir=job_dir / "output",
                log_path=job_dir / "logs" / "job.log",
                original_names=("a_R1.fastq.gz", "a_R2.fastq.gz"),
                original_sha=(None, None),
                claimed=None,
            )
        if plan:
            plan_and_insert_job(
                job_id=job_id,
                owner=self.owner,
                sample=sample,
                assemblers=list(assemblers),
                threads=2,
                spades_kmers=None,
                spades_careful=True,
                input_r1=str(paths[0]),
                input_r2=str(paths[1]),
                output_dir=str(job_dir / "output"),
                log_path=str(job_dir / "logs" / "job.log"),
            )
        return job_id

    def job_row(self, job_id):
        with pg.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM jobs WHERE id = %s", (job_id,))
                return cur.fetchone()

    def step_statuses(self, job_id):
        with pg.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT step_name, status FROM job_steps WHERE job_id = %s", (job_id,))
                return {row["step_name"]: row["status"] for row in cur.fetchall()}

    def set_status(self, job_id, status):
        with pg.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE jobs SET status = %s WHERE id = %s", (status, job_id))


class CatalogIntakeTests(PgCatalogBase):
    def test_intake_creates_sample_batch_job_and_lists_through_pg_execute(self):
        job_id = self.new_job(plan=False)
        with connection() as db:
            row = execute(
                db,
                "SELECT * FROM jobs WHERE id = %s AND owner = %s", (job_id, self.owner)
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["status"], "queued")
            self.assertIs(row["spades_careful"], True)
            self.assertEqual(row["id"], job_id)  # UUID comes back as str
            self.assertEqual(
                execute(
                    db,
                    "SELECT COUNT(*) AS total FROM samples WHERE owner = %s", (self.owner,)
                ).fetchone()["total"],
                1,
            )
            batch = execute(
                db,
                "SELECT r1_filename FROM sequencing_batches WHERE owner = %s AND sample_id = %s",
                (self.owner, row["sample_id"]),
            ).fetchone()
            self.assertEqual(batch["r1_filename"], "a_R1.fastq.gz")
            notices = execute(
                db,
                "SELECT kind FROM notices WHERE owner = %s", (self.owner,)
            ).fetchall()
            self.assertEqual([item["kind"] for item in notices], ["submitted"])
        payload = serialize_job(row)
        json.dumps(payload)
        self.assertRegex(payload["created_at"], r"^\d{4}-\d\d-\d\dT.*Z$")

    def test_reuse_or_create_sample_is_idempotent(self):
        with connection() as db:
            first = reuse_or_create_sample(db, self.owner, "same")
            second = reuse_or_create_sample(db, self.owner, "same")
            self.assertEqual(first, second)
            # Transaction must still be usable after the conflict path.
            self.assertEqual(execute(db, "SELECT 1 AS one").fetchone()["one"], 1)

    def test_unique_violation_maps_to_shared_integrity_error(self):
        with connection() as db:
            sample_id = reuse_or_create_sample(db, self.owner, "dup")
        with self.assertRaises(IntegrityError):
            with connection() as db:
                execute(
                    db,
                    "INSERT INTO samples (id, owner, name) VALUES (%s, %s, %s)",
                    (str(uuid.uuid4()), self.owner, "dup"),
                )
        with connection() as db:
            self.assertEqual(reuse_or_create_sample(db, self.owner, "dup"), sample_id)

    def test_claimed_uploads_are_consumed(self):
        uploads = []
        with connection() as db:
            for role in ("r1", "r2"):
                upload_id = str(uuid.uuid4())
                execute(
                    db,
                    "INSERT INTO uploads (id, owner, role, filename, size, chunk_size, "
                    "chunk_count, sha256, status, assembled_path) "
                    "VALUES (%s, %s, %s, %s, 4, 4, 1, %s, 'completed', %s)",
                    (upload_id, self.owner, role, role + ".fastq", "a" * 64, "/x/" + role),
                )
                uploads.append({"id": upload_id})
        job_id = str(uuid.uuid4())
        job_dir = self.root / job_id
        with connection() as db:
            insert_new_job_catalog(
                db,
                owner=self.owner,
                sample="claimed",
                job_id=job_id,
                assembler_list=["spades"],
                threads=1,
                kmers_text=None,
                spades_careful=False,
                input_paths=(job_dir / "R1.fastq", job_dir / "R2.fastq"),
                output_dir=job_dir / "output",
                log_path=job_dir / "job.log",
                original_names=("r1.fastq", "r2.fastq"),
                original_sha=("a" * 64, "a" * 64),
                claimed=uploads,
            )
        with connection() as db:
            statuses = {
                row["status"]
                for row in execute(
                    db,
                    "SELECT status FROM uploads WHERE owner = %s", (self.owner,)
                ).fetchall()
            }
        self.assertEqual(statuses, {"consumed"})

    def test_failed_intake_rolls_back_everything(self):
        job_id = str(uuid.uuid4())
        job_dir = self.root / job_id
        with self.assertRaises(ValueError):
            with connection() as db:
                insert_new_job_catalog(
                    db,
                    owner=self.owner,
                    sample="rollback",
                    job_id=job_id,
                    assembler_list=["spades"],
                    threads=1,
                    kmers_text=None,
                    spades_careful=False,
                    input_paths=(job_dir / "R1.fastq", job_dir / "R2.fastq"),
                    output_dir=job_dir / "output",
                    log_path=job_dir / "job.log",
                    original_names=("r1", "r2"),
                    original_sha=(None, None),
                    claimed=[{"id": str(uuid.uuid4())}, {"id": str(uuid.uuid4())}],
                )
        self.assertIsNone(self.job_row(job_id))
        with connection() as db:
            self.assertEqual(
                execute(db, "SELECT COUNT(*) AS total FROM samples WHERE owner = %s", (self.owner,)).fetchone()["total"],
                0,
            )

    def test_rerun_inherits_sample_and_batch(self):
        source_id = self.new_job(plan=False)
        new_id = str(uuid.uuid4())
        with connection() as db:
            source = execute(db, "SELECT * FROM jobs WHERE id = %s", (source_id,)).fetchone()
            insert_rerun_job_catalog(
                db,
                owner=self.owner,
                source_row=source,
                new_id=new_id,
                input_r1=self.root / "r1",
                input_r2=self.root / "r2",
                output_dir=self.root / "out",
                log_path=self.root / "log",
            )
        rerun = self.job_row(new_id)
        self.assertEqual(str(rerun["rerun_of"]), source_id)
        self.assertEqual(rerun["sample_id"], self.job_row(source_id)["sample_id"])

    def test_history_style_queries_run_on_postgres(self):
        first = self.new_job(sample="alpha_one", plan=False)
        second = self.new_job(sample="beta_two", plan=False)
        self.set_status(second, "running")
        with connection() as db:
            rows = execute(
                db,
                "SELECT id FROM jobs WHERE owner = %s AND strpos(sample, %s) > 0 "
                "ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
                (self.owner, "alpha", 10, 0),
            ).fetchall()
            self.assertEqual([row["id"] for row in rows], [first])
            ordered = execute(
                db,
                "SELECT id FROM jobs WHERE owner = %s ORDER BY created_at DESC, id DESC",
                (self.owner,),
            ).fetchall()
            self.assertEqual([row["id"] for row in ordered], [second, first])
            usage = execute(
                db,
                "SELECT module_id, "
                "COUNT(*) FILTER (WHERE status = 'queued') AS queued, "
                "COUNT(*) FILTER (WHERE status = 'running') AS running, "
                "MAX(created_at) AS last_used_at FROM jobs WHERE owner = %s GROUP BY module_id",
                (self.owner,),
            ).fetchone()
            self.assertEqual((usage["queued"], usage["running"]), (1, 1))
            self.assertIsInstance(usage["last_used_at"], str)
            filtered = execute(
                db,
                "SELECT COUNT(*) AS total FROM jobs WHERE owner = %s AND created_at >= %s AND created_at < %s",
                (self.owner, "2000-01-01", "2999-01-01"),
            ).fetchone()["total"]
            self.assertEqual(filtered, 2)

    def test_compensate_failed_enqueue_marks_postgres_failed(self):
        job_id = self.new_job()
        compensate_failed_enqueue(job_id, "queue down")
        row = self.job_row(job_id)
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["error"], "queue down")
        self.assertEqual(set(self.step_statuses(job_id).values()), {"skipped"})


class CancelPostgresTests(PgCatalogBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"TOOL_RUNTIME": "local"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cancel_queued_job_updates_postgres(self):
        job_id = self.new_job()
        outcome = cancel.request_cancel(job_id, owner=self.owner)
        self.assertTrue(outcome.accepted)
        self.assertTrue(outcome.stopped)
        self.assertEqual((outcome.previous_status, outcome.status), ("queued", "cancelled"))
        row = self.job_row(job_id)
        self.assertEqual(row["status"], "cancelled")
        self.assertTrue(row["cancel_requested"])
        self.assertIsNotNone(row["cancel_requested_at"])
        self.assertIsNotNone(row["completed_at"])
        self.assertEqual(set(self.step_statuses(job_id).values()), {"cancelled"})

    def test_cancel_running_job_cancels_running_steps_after_stop(self):
        job_id = self.new_job()
        self.set_status(job_id, "running")
        with pg.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE job_steps SET status = 'running' WHERE job_id = %s AND step_name = 'fastp'",
                    (job_id,),
                )
        observed = {}

        def fake_stop(job):
            observed["job"] = self.job_row(job)["status"]
            observed["fastp"] = self.step_statuses(job)["fastp"]
            return True, None

        with mock.patch.object(cancel, "_stop_containers", side_effect=fake_stop):
            outcome = cancel.request_cancel(job_id)
        # Containers are stopped while the job is cancelling and the running step is still running.
        self.assertEqual(observed, {"job": "cancelling", "fastp": "running"})
        self.assertEqual(outcome.status, "cancelled")
        self.assertEqual(self.step_statuses(job_id)["fastp"], "cancelled")

    def test_stop_failure_leaves_cancelling_and_retry_finishes(self):
        job_id = self.new_job()
        self.set_status(job_id, "running")
        with mock.patch.object(cancel, "_stop_containers", return_value=(False, "docker down")):
            outcome = cancel.request_cancel(job_id)
        self.assertTrue(outcome.accepted)
        self.assertFalse(outcome.stopped)
        self.assertEqual(outcome.status, "cancelling")
        row = self.job_row(job_id)
        self.assertEqual(row["status"], "cancelling")
        self.assertIsNone(row["completed_at"])
        self.assertIn("docker down", row["error"])
        self.assertTrue(row["cancel_requested"])
        # A retry with a working runtime finishes the cancellation and clears the error.
        with mock.patch.object(cancel, "_stop_containers", return_value=(True, None)):
            retry = cancel.request_cancel(job_id)
        self.assertEqual(retry.status, "cancelled")
        row = self.job_row(job_id)
        self.assertEqual(row["status"], "cancelled")
        self.assertIsNone(row["error"])

    def test_docker_runtime_with_unreachable_engine_is_not_marked_cancelled(self):
        job_id = self.new_job()
        with mock.patch.dict(os.environ, {"TOOL_RUNTIME": "docker"}):
            with mock.patch(
                "scripts.docker_executor.get_executor", side_effect=RuntimeError("no engine")
            ):
                outcome = cancel.request_cancel(job_id)
        self.assertFalse(outcome.stopped)
        self.assertEqual(self.job_row(job_id)["status"], "cancelling")

    def test_terminal_or_foreign_jobs_are_rejected(self):
        job_id = self.new_job()
        self.set_status(job_id, "succeeded")
        outcome = cancel.request_cancel(job_id, owner=self.owner)
        self.assertFalse(outcome.accepted)
        self.assertEqual(self.job_row(job_id)["status"], "succeeded")
        other = self.new_job(sample="other")
        foreign = cancel.request_cancel(other, owner="someone_else")
        self.assertFalse(foreign.accepted)
        self.assertIsNone(foreign.status)
        self.assertEqual(self.job_row(other)["status"], "queued")


class FlaskPostgresTests(PgCatalogBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"TOOL_RUNTIME": "local"})
        patcher.start()
        self.addCleanup(patcher.stop)
        from web.app import create_app

        # create_app() repoints the process-wide temp dir at its data root: undo it
        # afterwards so other test modules keep a valid tempfile.tempdir.
        saved_env = {name: os.environ.get(name) for name in ("TMPDIR", "TMP", "TEMP")}
        saved_tempdir = tempfile.tempdir

        def restore_temp():
            tempfile.tempdir = saved_tempdir
            for name, value in saved_env.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

        self.addCleanup(restore_temp)
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key-not-for-production-32bytes",
                "SESSION_COOKIE_SECURE": False,
                "USERS": {self.owner: generate_password_hash("pw-pw-pw", method="scrypt")},
                "DATA_ROOT": self.root / "data",
            }
        )
        self.client = self.app.test_client()
        page = self.client.get("/login")
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data).group(1).decode()
        response = self.client.post(
            "/login",
            data={"csrf_token": token, "username": self.owner, "password": "pw-pw-pw"},
        )
        self.assertEqual(response.status_code, 302)
        dashboard = self.client.get("/")
        self.assertEqual(dashboard.status_code, 200)
        self.csrf = re.search(rb'name="csrf-token" content="([^"]+)"', dashboard.data).group(1).decode()

    def test_no_sqlite_database_is_created(self):
        self.assertNotIn("DATABASE", self.app.config)
        found = list((self.root / "data").rglob("*.sqlite3"))
        self.assertEqual(found, [])

    def test_pages_and_json_api_read_postgres(self):
        job_id = self.new_job(sample="visible_sample")
        for path in ("/overview", "/device", "/history", "/modules", "/"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        listing = self.client.get("/api/jobs")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual([job["id"] for job in listing.json["jobs"]], [job_id])
        detail = self.client.get("/api/jobs/{}".format(job_id))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json["job"]["status"], "queued")
        self.assertEqual(detail.json["job"]["sample"], "visible_sample")
        filtered = self.client.get("/history?sample=visible")
        self.assertIn(b"visible_sample", filtered.data)
        self.assertEqual(self.client.get("/api/jobs/not-a-uuid").status_code, 404)

    def test_job_page_and_status_api_link_sample_and_batch(self):
        job_id = self.new_job(sample="linked_sample")
        page = self.client.get("/jobs/{}".format(job_id))
        self.assertEqual(page.status_code, 200)
        self.assertEqual(self.client.get("/jobs/{}".format(uuid.uuid4())).status_code, 404)
        payload = self.client.get("/api/jobs/{}".format(job_id)).json["job"]
        self.assertEqual(payload["detail"]["sample_name"], "linked_sample")
        self.assertEqual(payload["detail"]["batch"]["r1_filename"], "a_R1.fastq.gz")

    def test_upload_session_is_written_and_read_through_web_pg(self):
        created = self.client.post(
            "/api/uploads",
            json={"filename": "reads_R1.fastq", "size": 4, "role": "r1"},
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(created.status_code, 201, created.data)
        upload = created.json["upload"]
        status = self.client.get("/api/uploads/{}".format(upload["id"]))
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json["upload"]["status"], "pending")
        chunk = self.client.put(
            "/api/uploads/{}/chunks/0".format(upload["id"]),
            data=b"ACGT",
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(chunk.status_code, 200, chunk.data)
        self.assertEqual(chunk.json["upload"]["status"], "uploading")
        self.assertEqual(
            self.client.get("/api/uploads/{}".format(uuid.uuid4())).status_code, 404
        )

    def test_notices_api_uses_postgres(self):
        self.new_job(sample="noticed")
        listing = self.client.get("/api/notices")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json["unread"], 1)
        marked = self.client.post("/api/notices/read", headers={"X-CSRF-Token": self.csrf})
        self.assertEqual(marked.status_code, 200)
        self.assertEqual(self.client.get("/api/notices").json["unread"], 0)

    def test_cancel_route_cancels_in_postgres(self):
        job_id = self.new_job()
        response = self.client.post(
            "/api/jobs/{}/cancel".format(job_id), headers={"X-CSRF-Token": self.csrf}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["job"]["status"], "cancelled")
        self.assertEqual(self.job_row(job_id)["status"], "cancelled")
        again = self.client.post(
            "/api/jobs/{}/cancel".format(job_id), headers={"X-CSRF-Token": self.csrf}
        )
        self.assertEqual(again.status_code, 409)

    def test_cancel_route_reports_stop_failure_and_keeps_cancelling(self):
        job_id = self.new_job()
        self.set_status(job_id, "running")
        with mock.patch.object(cancel, "_stop_containers", return_value=(False, "docker down")):
            response = self.client.post(
                "/api/jobs/{}/cancel".format(job_id), headers={"X-CSRF-Token": self.csrf}
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json["code"], "cancel_incomplete")
        self.assertEqual(response.json["job"]["status"], "cancelling")
        self.assertEqual(self.job_row(job_id)["status"], "cancelling")

    def test_cancel_route_hides_other_owners_jobs(self):
        job_id = self.new_job()
        with pg.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE jobs SET owner = %s WHERE id = %s", (self.owner + "_x", job_id))
        try:
            response = self.client.post(
                "/api/jobs/{}/cancel".format(job_id), headers={"X-CSRF-Token": self.csrf}
            )
            self.assertEqual(response.status_code, 404)
            self.assertEqual(self.job_row(job_id)["status"], "queued")
        finally:
            with pg.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM notices WHERE owner = %s", (self.owner,))
                    cur.execute("DELETE FROM jobs WHERE id = %s", (job_id,))


class MigrateLegacySqliteTests(PgCatalogBase):
    """The SQLite file here is only the *source* fixture for the one-off migration."""

    def build_legacy_database(self):
        from web.db_sqlite import SCHEMA

        path = self.root / "database" / "jobs.sqlite3"
        path.parent.mkdir()
        sample_id, batch_id, job_id = (str(uuid.uuid4()) for _ in range(3))
        finished_id = str(uuid.uuid4())
        db = sqlite3.connect(path)
        try:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO samples (id, owner, name) VALUES (?, ?, 'legacy')", (sample_id, self.owner))
            db.execute(
                "INSERT INTO sequencing_batches (id, owner, sample_id, r1_filename, r2_filename) "
                "VALUES (?, ?, ?, 'a1.fq', 'a2.fq')",
                (batch_id, self.owner, sample_id),
            )
            for job, status in ((job_id, "running"), (finished_id, "failed")):
                db.execute(
                    "INSERT INTO jobs (id, owner, status, assemblers, threads, sample, "
                    "spades_careful, input_r1, input_r2, output_dir, log_path, sample_id, "
                    "sequencing_batch_id, cancel_requested) VALUES (?, ?, ?, '[\"spades\"]', 2, "
                    "'legacy', 1, 'r1', 'r2', 'out', 'log', ?, ?, 0)",
                    (job, self.owner, status, sample_id, batch_id),
                )
            for job, name, status in (
                (job_id, "fastp", "succeeded"),
                (job_id, "spades", "running"),
                (job_id, "spades:quast:original", "queued"),
                (finished_id, "spades", "running"),
                (finished_id, "comparison", "queued"),
                ("00000000-0000-0000-0000-000000000000", "fastp", "succeeded"),
            ):
                db.execute(
                    "INSERT INTO job_steps (job_id, step_name, status) VALUES (?, ?, ?)",
                    (job, name, status),
                )
            db.execute(
                "INSERT INTO notices (owner, job_id, kind, message) VALUES (?, ?, 'submitted', 'legacy 已提交')",
                (self.owner, job_id),
            )
            db.execute(
                "INSERT INTO notices (owner, job_id, kind, message) "
                "VALUES (?, '00000000-0000-0000-0000-000000000000', 'disk', 'orphan')",
                (self.owner,),
            )
            db.commit()
        finally:
            db.close()
        return path, job_id, finished_id

    def test_migrates_job_steps_and_is_idempotent(self):
        from web.migrate_sqlite_to_postgres import migrate

        path, job_id, finished_id = self.build_legacy_database()
        before = path.read_bytes()
        first = migrate(path, backup_dir=self.root / "backups")
        self.assertEqual(path.read_bytes(), before)  # source untouched
        self.assertTrue(Path(first["backup"]).is_file())
        self.assertEqual(Path(first["backup"]).read_bytes(), before)
        self.assertEqual(first["jobs"], 2)
        self.assertEqual(first["job_steps"], 6)
        self.assertEqual(first["skipped"]["job_steps"], 1)
        self.assertEqual(first["skipped"]["notices_job_unlinked"], 1)

        steps = {}
        with pg.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT job_id::text AS job_id, step_name, step_type, worker_type, status, software "
                    "FROM job_steps WHERE job_id IN (%s, %s)",
                    (job_id, finished_id),
                )
                for row in cur.fetchall():
                    steps[(row["job_id"], row["step_name"])] = row
                cur.execute("SELECT job_id, kind FROM notices WHERE owner = %s ORDER BY id", (self.owner,))
                notices = cur.fetchall()
        self.assertEqual(steps[(job_id, "fastp")]["step_type"], "fastp")
        self.assertEqual(steps[(job_id, "spades")]["step_type"], "assembly")
        self.assertEqual(steps[(job_id, "spades")]["worker_type"], "assembly")
        self.assertEqual(steps[(job_id, "spades:quast:original")]["step_type"], "quast")
        self.assertEqual(steps[(job_id, "spades:quast:original")]["status"], "queued")
        self.assertEqual(steps[(finished_id, "comparison")]["step_type"], "summary")
        # Stale non-terminal steps of a finished job are reconciled, not left "running".
        self.assertEqual(steps[(finished_id, "spades")]["status"], "failed")
        self.assertEqual(steps[(finished_id, "comparison")]["status"], "skipped")
        self.assertEqual([str(n["job_id"]) if n["job_id"] else None for n in notices], [job_id, None])

        job = self.job_row(job_id)
        self.assertIs(job["spades_careful"], True)
        self.assertEqual(job["status"], "running")

        second = migrate(path, backup_dir=self.root / "backups")
        self.assertEqual(second["job_steps"], 6)
        with pg.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) AS total FROM job_steps WHERE job_id IN (%s, %s)",
                    (job_id, finished_id),
                )
                self.assertEqual(cur.fetchone()["total"], 5)
                cur.execute("SELECT COUNT(*) AS total FROM notices WHERE owner = %s", (self.owner,))
                self.assertEqual(cur.fetchone()["total"], 2)


if __name__ == "__main__":
    unittest.main()
