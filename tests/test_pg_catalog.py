"""Real-PostgreSQL integration tests for the catalog / cancel path.

These are integration tests against an actual PostgreSQL server, not a mocked database.
They are skipped unless DATABASE_URL is set. Use a throwaway database:

    docker run -d --name ba-test-pg -e POSTGRES_PASSWORD=testpw -e POSTGRES_DB=ba_test \
        -p 127.0.0.1:55432:5432 postgres:16
    DATABASE_URL=postgresql://postgres:testpw@127.0.0.1:55432/ba_test \
        PYTHONPATH=. python -m unittest discover -s tests -p 'test_pg_catalog.py'

Every test uses a unique owner and removes its own rows afterwards.
"""

import hashlib
import json
import os
import re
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

from web.infra import pg
from web.tasks import task_cancel as cancel
from web.intake.job_catalog import insert_new_job_catalog, insert_rerun_job_catalog
from web.intake.sample_catalog import reuse_or_create_sample
from web.infra.pg import IntegrityError, connection, execute
from web.read_models.job_serialize import serialize_job
from web.tasks.work_item_delivery import compensate_failed_enqueue
from web.migrate_pg import apply_migrations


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

    def new_job(
        self,
        *,
        sample="isolate_1",
        assemblers=("spades", "megahit"),
        sample_profile=None,
        batch_label=None,
        platform=None,
    ):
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
                sample_profile=sample_profile,
                batch_label=batch_label,
                platform=platform,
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
        job_id = self.new_job()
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

    def test_blank_profile_fields_do_not_wipe_stored_values(self):
        filled = {
            "display_name": "一号分离株",
            "species_name": "大肠杆菌",
            "strain_code": "ST11",
            "sample_type": "粪便",
            "submitter": "实验室",
            "collected_on": None,
            "notes": "初次",
        }
        with connection() as db:
            sample_id = reuse_or_create_sample(db, self.owner, "SAMP01", filled)
            reuse_or_create_sample(
                db,
                self.owner,
                "SAMP01",
                {
                    "display_name": None,
                    "species_name": "沙门氏菌",
                    "strain_code": None,
                    "sample_type": None,
                    "submitter": None,
                    "collected_on": None,
                    "notes": None,
                },
            )
            row = execute(
                db,
                "SELECT display_name, species_name, strain_code, notes FROM samples WHERE id = %s",
                (sample_id,),
            ).fetchone()
        self.assertEqual(row["display_name"], "一号分离株")
        self.assertEqual(row["species_name"], "沙门氏菌")
        self.assertEqual(row["strain_code"], "ST11")
        self.assertEqual(row["notes"], "初次")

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

    def test_step_plan_failure_rolls_back_job_and_preserves_uploads(self):
        uploads = []
        with connection() as db:
            for role in ("r1", "r2"):
                upload_id = str(uuid.uuid4())
                execute(
                    db,
                    "INSERT INTO uploads (id, owner, role, filename, size, chunk_size, "
                    "chunk_count, sha256, status, assembled_path) "
                    "VALUES (%s, %s, %s, %s, 4, 4, 1, %s, 'completed', %s)",
                    (upload_id, self.owner, role, role + ".fastq", "b" * 64, "/x/" + role),
                )
                uploads.append({"id": upload_id})
        job_id = str(uuid.uuid4())
        job_dir = self.root / job_id
        with mock.patch(
            "web.tasks.job_plan.attach_job_plan",
            side_effect=RuntimeError("step plan failed"),
        ):
            with self.assertRaisesRegex(RuntimeError, "step plan failed"):
                with connection() as db:
                    insert_new_job_catalog(
                        db,
                        owner=self.owner,
                        sample="atomic",
                        job_id=job_id,
                        assembler_list=["spades"],
                        threads=1,
                        kmers_text=None,
                        spades_careful=False,
                        input_paths=(job_dir / "R1.fastq", job_dir / "R2.fastq"),
                        output_dir=job_dir / "output",
                        log_path=job_dir / "job.log",
                        original_names=("r1.fastq", "r2.fastq"),
                        original_sha=("b" * 64, "b" * 64),
                        claimed=uploads,
                    )

        self.assertIsNone(self.job_row(job_id))
        with connection() as db:
            statuses = {
                row["status"]
                for row in execute(
                    db,
                    "SELECT status FROM uploads WHERE owner = %s",
                    (self.owner,),
                ).fetchall()
            }
        self.assertEqual(statuses, {"completed"})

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
        source_id = self.new_job()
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
        first = self.new_job(sample="alpha_one")
        second = self.new_job(sample="beta_two")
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

    def test_compensate_failed_enqueue_keeps_job_recoverable(self):
        job_id = self.new_job()
        compensate_failed_enqueue(job_id, "queue down")
        row = self.job_row(job_id)
        self.assertEqual(row["status"], "queued")
        self.assertEqual(row["error"], "queue down")
        self.assertNotIn("skipped", set(self.step_statuses(job_id).values()))


class CancelPostgresTests(PgCatalogBase):
    def test_cancel_queued_job_updates_postgres(self):
        job_id = self.new_job()
        with mock.patch.object(cancel, "_stop_containers", return_value=(True, None)):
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
        stop_patch = mock.patch.object(cancel, "_stop_containers", return_value=(True, None))
        stop_patch.start()
        self.addCleanup(stop_patch.stop)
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
        from web.accounts.users_store import upsert_users

        password_hash = generate_password_hash("pw-pw-pw", method="scrypt")
        upsert_users({self.owner: password_hash})
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key-not-for-production-32bytes",
                "SESSION_COOKIE_SECURE": False,
                "USERS": {self.owner: password_hash},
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

    def tearDown(self):
        with pg.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM users WHERE username = %s", (self.owner,))
        super().tearDown()

    def test_runtime_has_no_local_database_setting(self):
        self.assertNotIn("DATABASE", self.app.config)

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
        filtered = self.client.get("/history?q=visible")
        self.assertIn(b"visible_sample", filtered.data)
        self.assertEqual(self.client.get("/api/jobs/not-a-uuid").status_code, 404)

    def test_assembly_result_downloads_follow_method_and_length_scope(self):
        job_id = self.new_job(sample="assembly_downloads", assemblers=("spades", "megahit"))
        output = Path(self.app.config["DATA_ROOT"]) / "jobs" / job_id / "output"
        outputs = {
            "assemblies/spades/contigs.fasta": ">spades-original\nACGT\n",
            "assemblies/spades/contigs_gt500bp.fasta": ">spades-gt500\nACGT\n",
            "assemblies/megahit/final.contigs.fa": ">megahit-original\nTGCA\n",
            "assemblies/megahit/contigs_gt1000bp.fasta": ">megahit-gt1000\nTGCA\n",
            "quast/spades/gt500bp/report.tsv": "# contigs\t1\nN50\t10\n",
            "quast/megahit/gt1000bp/report.tsv": "# contigs\t1\nN50\t20\n",
        }
        for relative, content in outputs.items():
            path = output / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        (output / "comparison.tsv").write_text(
            "Assembler\tN50\nspades\t10\nmegahit\t20\n",
            encoding="utf-8",
        )
        with connection() as db:
            execute(db, "UPDATE jobs SET output_dir = %s WHERE id = %s", (str(output), job_id))

        page = self.client.get("/jobs/{}?tab=results".format(job_id))
        self.assertEqual(page.status_code, 200)
        page_text = page.get_data(as_text=True)
        self.assertIn("/assemblies/spades/original/download", page_text)
        self.assertIn("/assemblies/spades/gt500/download", page_text)
        self.assertIn("/assemblies/megahit/gt1000/download", page_text)
        self.assertNotIn("/assemblies/megahit/gt500/download", page_text)

        cases = (
            (
                "spades",
                "original",
                "spades-original",
                "assembly_downloads-spades-original-contigs.fasta",
            ),
            (
                "spades",
                "gt500",
                "spades-gt500",
                "assembly_downloads-spades-gt500-contigs_gt500bp.fasta",
            ),
            (
                "megahit",
                "gt1000",
                "megahit-gt1000",
                "assembly_downloads-megahit-gt1000-contigs_gt1000bp.fasta",
            ),
        )
        for assembler, scope, content, filename in cases:
            response = self.client.get(
                "/api/jobs/{}/assemblies/{}/{}/download".format(job_id, assembler, scope)
            )
            self.assertEqual(response.status_code, 200)
            self.assertIn(content.encode(), response.data)
            self.assertIn(filename, response.headers["Content-Disposition"])
            response.close()

        self.assertEqual(
            self.client.get(
                "/api/jobs/{}/assemblies/unicycler/original/download".format(job_id)
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                "/api/jobs/{}/assemblies/spades/unknown/download".format(job_id)
            ).status_code,
            404,
        )

    def test_overview_cards_link_to_status_filters(self):
        empty = self.client.get("/overview")
        empty_text = empty.get_data(as_text=True)
        self.assertIn("还没有分析任务", empty_text)
        self.assertIn(">首页</span>", empty_text)
        self.assertIn(">任务列表</span>", empty_text)
        self.assertNotIn(">用户管理</span>", empty_text)
        self.assertIn(">硬件信息</span>", empty_text)
        self.assertIn("物种鉴定", empty_text)
        self.assertIn("规划中", empty_text)
        self.assertNotIn(">物种鉴定</a>", empty_text)
        self.assertNotIn("样本管理", empty_text)
        self.assertNotIn(">工作台</span>", empty_text)
        modules = self.client.get("/modules").get_data(as_text=True)
        self.assertIn("物种鉴定", modules)
        self.assertIn("分子分型", modules)
        self.assertIn("规划中", modules)
        self.assertIn("<h3>基因组 de novo 组装</h3>", modules)
        self.assertIn("De novo genome assembly", modules)
        self.assertIn(">GA<", modules)
        self.assertNotIn("genome-assembly", modules)
        self.assertNotIn(">BA<", modules)
        self.assertIn(">GA<", empty_text)
        self.assertNotIn(">BA<", empty_text)
        self.assertNotIn(">物种鉴定</a>", modules)
        self.assertNotIn("更多分析模块", modules)
        self.assertNotIn("基因组分析", modules)
        self.assertNotIn("流水线所用软件", modules)
        self.assertNotIn("CATEGORY", modules)
        self.assertIn("is-single", modules)
        self.assertIn(b'href="/history?status=cancelled"', empty.data)
        self.assertNotIn("样本处理记录".encode(), empty.data)
        empty_history = self.client.get("/history")
        self.assertIn("还没有任务".encode(), empty_history.data)
        self.assertIn("条任务".encode(), empty_history.data)
        self.assertNotIn("样本处理记录".encode(), empty_history.data)
        samples = {
            "queued": "queued_sample",
            "running": "running_sample",
            "cancelling": "cancelling_sample",
            "cancelled": "cancelled_sample",
            "succeeded": "succeeded_sample",
            "partial_success": "partial_sample",
            "failed": "failed_sample",
        }
        for status, sample in samples.items():
            job_id = self.new_job(sample=sample)
            if status != "queued":
                self.set_status(job_id, status)
        page = self.client.get("/overview")
        body = page.get_data(as_text=True)
        self.assertIn('href="/history"', body)
        for status in samples:
            self.assertIn('href="/history?status={}"'.format(status), body)
        self.assertNotIn("running +", body)
        failed = self.client.get("/history?status=failed")
        failed_body = failed.get_data(as_text=True)
        self.assertIn("failed_sample", failed_body)
        self.assertNotIn("queued_sample", failed_body)
        self.assertIn("条符合条件的任务", failed_body)
        self.assertNotIn("样本处理记录", failed_body)

    def test_history_shows_step_progress(self):
        job_id = self.new_job(sample="progress_sample", assemblers=("spades",))
        self.set_status(job_id, "running")
        with pg.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE job_steps SET status = 'succeeded' "
                    "WHERE job_id = %s AND step_type IN ('validatefastq', 'fastp')",
                    (job_id,),
                )
                self.assertEqual(cur.rowcount, 2)
                cur.execute(
                    "UPDATE job_steps SET status = 'running' "
                    "WHERE job_id = %s AND step_type = 'assembly'",
                    (job_id,),
                )
                self.assertEqual(cur.rowcount, 1)
        body = self.client.get("/history").get_data(as_text=True)
        self.assertIn("step-progress", body)
        self.assertIn("step-bar", body)
        self.assertIn("is-succeeded", body)
        self.assertIn("is-running", body)
        self.assertIn("2</b> / 7 步", body)
        detail = self.client.get("/jobs/{}".format(job_id)).get_data(as_text=True)
        self.assertIn("步骤进度", detail)
        self.assertIn("2 / 7 步", detail)
        self.assertIn("pipeline-step-progress", detail)

    def test_overview_shows_stations_charts_and_gauges(self):
        job_id = self.new_job(sample="station_sample")
        self.set_status(job_id, "running")
        with pg.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE job_steps SET status = 'running' "
                    "WHERE job_id = %s AND step_type = 'fastp'",
                    (job_id,),
                )
                self.assertEqual(cur.rowcount, 1)
        body = self.client.get("/overview").get_data(as_text=True)
        self.assertIn("流水线现状", body)
        busy = re.findall(r'<li class="station is-busy">(.*?)</li>', body, re.S)
        self.assertEqual(len(busy), 1)
        self.assertIn("fastp", busy[0])
        self.assertIn('<strong class="station-count">1</strong>', busy[0])
        self.assertIn("近 14 天提交", body)
        self.assertIn("单日最多 1 个", body)
        self.assertIn("任务状态分布", body)
        self.assertIn("本机资源", body)
        self.assertIn("<progress", body)
        self.assertNotIn('style="', body)

    def test_second_category_is_labeled(self):
        self.app.config["ANALYSIS_MODULES"] = (
            *self.app.config["ANALYSIS_MODULES"],
            {
                "id": "future-module",
                "name": "后续分析模块",
                "code": "FM",
                "description": "另一类分析。",
                "endpoint": "overview",
                "category": "amr-analysis",
            },
        )
        page = self.client.get("/modules").get_data(as_text=True)
        self.assertIn("基因组分析", page)
        self.assertIn("category-rail", page)
        self.assertIn("1 个模块", page)
        self.assertIn("后续分析模块", page)
        self.assertNotIn("is-single", page)
        self.assertNotIn("流水线所用软件", page)
        self.assertLess(page.find("基因组分析"), page.find("后续分析模块"))

    def test_job_page_shows_optional_sample_and_batch_text(self):
        job_id = self.new_job(
            sample="PROF01",
            sample_profile={
                "display_name": "一号分离株",
                "species_name": "大肠杆菌",
                "strain_code": None,
                "sample_type": None,
                "submitter": None,
                "collected_on": None,
                "notes": None,
            },
            batch_label="批次-7",
            platform="Illumina",
        )
        page = self.client.get("/jobs/{}".format(job_id))
        self.assertEqual(page.status_code, 200)
        body = page.get_data(as_text=True)
        self.assertIn("样本编号", body)
        self.assertIn("PROF01", body)
        self.assertIn("一号分离株", body)
        self.assertIn("大肠杆菌", body)
        self.assertIn("批次-7", body)
        self.assertIn("Illumina", body)
        self.assertIn("暂无数据", body)
        self.assertIn("样本编号", self.client.get("/").get_data(as_text=True))
        self.assertIn("样本编号", self.client.get("/history").get_data(as_text=True))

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

    def _upload_bytes(self, filename, payload, role="r1"):
        created = self.client.post(
            "/api/uploads",
            json={"filename": filename, "size": len(payload), "role": role},
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(created.status_code, 201, created.data)
        upload_id = created.json["upload"]["id"]
        chunk = self.client.put(
            "/api/uploads/{}/chunks/0".format(upload_id),
            data=payload,
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(chunk.status_code, 200, chunk.data)
        return upload_id

    def test_complete_upload_accepts_valid_fastq(self):
        payload = b"@r1\nACGT\n+\nIIII\n"
        upload_id = self._upload_bytes("reads_R1.fastq", payload)
        digest = hashlib.sha256(payload).hexdigest()
        done = self.client.post(
            "/api/uploads/{}/complete".format(upload_id),
            json={"sha256": digest},
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(done.status_code, 200, done.data)
        self.assertEqual(done.json["upload"]["status"], "completed")
        self.assertEqual(done.json["upload"]["sha256"], digest)

    def test_complete_upload_rejects_checksum_mismatch(self):
        payload = b"@r1\nACGT\n+\nIIII\n"
        upload_id = self._upload_bytes("reads_R1.fastq", payload)
        done = self.client.post(
            "/api/uploads/{}/complete".format(upload_id),
            json={"sha256": "0" * 64},
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(done.status_code, 400, done.data)
        self.assertEqual(done.json["code"], "checksum_mismatch")
        status = self.client.get("/api/uploads/{}".format(upload_id))
        self.assertEqual(status.json["upload"]["status"], "failed")

    def test_complete_upload_rejects_invalid_fastq(self):
        payload = b"not-a-gzip-stream"
        upload_id = self._upload_bytes("reads_R1.fastq.gz", payload)
        digest = hashlib.sha256(payload).hexdigest()
        done = self.client.post(
            "/api/uploads/{}/complete".format(upload_id),
            json={"sha256": digest},
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(done.status_code, 400, done.data)
        self.assertEqual(done.json["code"], "fastq_invalid")
        status = self.client.get("/api/uploads/{}".format(upload_id))
        self.assertEqual(status.json["upload"]["status"], "failed")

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


if __name__ == "__main__":
    unittest.main()
