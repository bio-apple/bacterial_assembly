"""暂存: Staging rollback/commit and task acceptance failure points (no PostgreSQL)."""

from __future__ import annotations

import tempfile
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from web.intake.task_staging import Staging


class StagingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_rollback_restores_moved_reads_and_removes_created_dirs(self):
        source = self.root / "validated" / "R1.fastq"
        source.parent.mkdir()
        source.write_text("@r\nA\n+\nI\n")
        job_dir = self.root / "jobs" / "j1"
        input_dir = job_dir / "input"
        staging = Staging()
        staging.track_file(input_dir / "R1.fastq")
        staging.track_dir(input_dir, job_dir)
        staging.make_dirs(input_dir)
        staging.move_in(source, input_dir / "R1.fastq")
        self.assertFalse(source.exists())
        staging.rollback()
        self.assertTrue(source.is_file())
        self.assertFalse(job_dir.exists())

    def test_rollback_is_idempotent_and_commit_disarms_it(self):
        tree = self.root / "tree"
        (tree / "a").mkdir(parents=True)
        staging = Staging()
        staging.track_tree(tree)
        staging.commit()
        staging.rollback()
        self.assertTrue(tree.exists())

        staging = Staging()
        staging.track_tree(tree)
        staging.rollback()
        staging.rollback()
        self.assertFalse(tree.exists())


class _FakeDb:
    @contextmanager
    def cursor(self):
        yield object()


@contextmanager
def _fake_connection():
    yield _FakeDb()


class AcceptanceFailureTests(unittest.TestCase):
    """Each failure point leaves no task directories and puts reads back."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.config = {
            "JOBS_ROOT": root / "jobs",
            "UPLOAD_VALIDATED": root / "validated",
            "STAGING_ROOT": root / "staging",
            "TEMP_ROOT": root / "tmp",
        }
        validated = self.config["UPLOAD_VALIDATED"] / "s1"
        validated.mkdir(parents=True)
        self.sources = [validated / "r1.fastq.gz", validated / "r2.fastq.gz"]
        for path in self.sources:
            path.write_bytes(b"reads")
        self.claimed = [
            {
                "id": str(uuid.uuid4()),
                "filename": "s_R{}.fastq.gz".format(index),
                "sha256": None,
                "assembled_path": str(path),
            }
            for index, path in enumerate(self.sources, start=1)
        ]

    def tearDown(self):
        self.tmp.cleanup()

    def create(self, **overrides):
        from web.intake.analysis_task_intake import create_analysis_task

        kwargs = dict(
            connection=_fake_connection,
            owner="alice",
            sample="s1",
            assembler_list=["spades"],
            threads=2,
            kmers_text="",
            spades_careful=False,
            sample_profile=None,
            batch_label=None,
            platform=None,
            claimed=self.claimed,
            config=self.config,
        )
        kwargs.update(overrides)
        return create_analysis_task(**kwargs)

    def assert_rolled_back(self):
        jobs = self.config["JOBS_ROOT"]
        self.assertEqual(list(jobs.glob("*")) if jobs.exists() else [], [])
        for path in self.sources:
            self.assertTrue(path.is_file(), "{} was not restored".format(path))

    def test_unanalyzable_reads_roll_back_before_catalog(self):
        from web.intake.analysis_task_intake import AnalysisIntakeError

        with mock.patch(
            "web.intake.ingest.require_analyzable_reads", side_effect=ValueError("bad pair")
        ), mock.patch("web.intake.analysis_task_intake.insert_new_job_catalog") as catalog:
            with self.assertRaises(AnalysisIntakeError) as caught:
                self.create()
        self.assertEqual(caught.exception.code, "upload_value")
        catalog.assert_not_called()
        self.assert_rolled_back()

    def test_catalog_storage_error_rolls_back(self):
        from web.intake.analysis_task_intake import AnalysisIntakeError

        with mock.patch("web.intake.ingest.require_analyzable_reads"), mock.patch(
            "web.intake.analysis_task_intake.insert_new_job_catalog",
            side_effect=OSError(28, "No space left"),
        ):
            with self.assertRaises(AnalysisIntakeError) as caught:
                self.create()
        self.assertEqual(caught.exception.code, "storage_error")
        self.assertEqual(caught.exception.status, 507)
        self.assert_rolled_back()

    def test_failure_after_catalog_write_rolls_back(self):
        from web.tasks import task_lifecycle

        with mock.patch("web.intake.ingest.require_analyzable_reads"), mock.patch(
            "web.intake.analysis_task_intake.insert_new_job_catalog"
        ), mock.patch.object(
            task_lifecycle, "find_fresh_idempotent_job", return_value=None
        ), mock.patch.object(
            task_lifecycle,
            "store_idempotency_key",
            side_effect=RuntimeError("db went away"),
        ):
            with self.assertRaises(RuntimeError):
                self.create(idempotency_key="key-0123456789ab")
        self.assert_rolled_back()

    def test_success_keeps_task_directory_and_enqueues(self):
        sentinel = object()
        with mock.patch("web.intake.ingest.require_analyzable_reads"), mock.patch(
            "web.intake.analysis_task_intake.insert_new_job_catalog"
        ), mock.patch(
            "web.intake.analysis_task_intake.enqueue_analysis_task", return_value=sentinel
        ) as enqueue:
            result = self.create()
        self.assertIs(result, sentinel)
        enqueue.assert_called_once()
        job_dirs = list(self.config["JOBS_ROOT"].glob("*"))
        self.assertEqual(len(job_dirs), 1)
        moved = sorted(p.name for p in (job_dirs[0] / "input").iterdir())
        self.assertEqual(moved, ["R1.fastq.gz", "R2.fastq.gz"])

    def test_missing_sessions_are_rejected_without_touching_disk(self):
        from web.intake.analysis_task_intake import AnalysisIntakeError

        with self.assertRaises(AnalysisIntakeError) as caught:
            self.create(claimed=None)
        self.assertEqual(caught.exception.code, "fastq_invalid")
        self.assert_rolled_back()


class RerunAssemblerParseTests(unittest.TestCase):
    def test_invalid_assemblers_json_raises_intake_error(self):
        from web.intake.analysis_task_intake import (
            AnalysisIntakeError,
            commit_rerun_analysis,
        )

        with self.assertRaises(AnalysisIntakeError) as caught:
            commit_rerun_analysis(
                connection=lambda: None,
                source_row={
                    "assemblers": "not-json",
                    "module_id": "bacterial-assembly",
                    "id": "source-job",
                },
                owner="alice",
                threads=2,
                jobs_root=Path("/tmp"),
                temp_root=Path("/tmp"),
                data_root=Path("/tmp"),
            )
        self.assertEqual(caught.exception.code, "parameter_invalid")
        self.assertEqual(caught.exception.status, 409)
        self.assertIn("原来的参数不完整", caught.exception.message)

    def test_non_list_assemblers_json_raises_intake_error(self):
        from web.intake.analysis_task_intake import (
            AnalysisIntakeError,
            commit_rerun_analysis,
        )

        with self.assertRaises(AnalysisIntakeError) as caught:
            commit_rerun_analysis(
                connection=lambda: None,
                source_row={
                    "assemblers": '{"spades": true}',
                    "module_id": "bacterial-assembly",
                    "id": "source-job",
                },
                owner="alice",
                threads=2,
                jobs_root=Path("/tmp"),
                temp_root=Path("/tmp"),
                data_root=Path("/tmp"),
            )
        self.assertEqual(caught.exception.code, "parameter_invalid")
        self.assertEqual(caught.exception.status, 409)


class CopyJobInputsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data_root = self.root / "data"
        self.input_dir = self.root / "input"
        self.input_dir.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_copies_existing_reads_into_r1_r2_names(self):
        from web.intake.task_staging import copy_job_inputs

        source_dir = self.data_root / "jobs" / "src" / "input"
        source_dir.mkdir(parents=True)
        r1 = source_dir / "reads_R1.fastq"
        r2 = source_dir / "reads_R2.fastq"
        r1.write_text("@r1\nACGT\n+\nIIII\n")
        r2.write_text("@r2\nTGCA\n+\nIIII\n")
        copied_r1, copied_r2 = copy_job_inputs(
            {"input_r1": str(r1), "input_r2": str(r2)},
            self.input_dir,
            self.data_root,
        )
        self.assertEqual(copied_r1.name, "R1.fastq")
        self.assertEqual(copied_r2.name, "R2.fastq")
        self.assertEqual(copied_r1.read_text(), r1.read_text())
        self.assertEqual(copied_r2.read_text(), r2.read_text())

    def test_missing_source_raises_file_not_found(self):
        from web.intake.task_staging import copy_job_inputs

        missing = self.data_root / "jobs" / "src" / "input" / "gone.fastq"
        with self.assertRaises(FileNotFoundError):
            copy_job_inputs(
                {"input_r1": str(missing), "input_r2": str(missing)},
                self.input_dir,
                self.data_root,
            )


if __name__ == "__main__":
    unittest.main()
