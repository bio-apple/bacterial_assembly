"""Task deletion removes only that task's files under the data root."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from web.tasks.job_delete import artifact_paths, remove_owned_job


class ArtifactPathTests(unittest.TestCase):
    def test_job_tree_archive_and_report_are_included(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            job_id = "40cbc529-0538-4a59-856f-7d32bf0d1af1"
            job_dir = root / "jobs" / job_id
            (job_dir / "output").mkdir(parents=True)
            (job_dir / "work").mkdir()
            archive = root / "archive" / f"{job_id}.tar.gz"
            archive.parent.mkdir()
            archive.write_bytes(b"tar")
            report = root / "reports" / job_id
            report.mkdir(parents=True)
            (report / "report.html").write_text("report", encoding="utf-8")
            other = root / "jobs" / "other"
            other.mkdir()
            (other / "keep.txt").write_text("stay", encoding="utf-8")

            paths = artifact_paths(
                {
                    "id": job_id,
                    "output_dir": str(job_dir / "output"),
                    "archive_path": str(archive),
                },
                root,
            )
            self.assertEqual(paths, [job_dir.resolve(), archive.resolve(), report.resolve()])
            self.assertTrue((other / "keep.txt").is_file())

    def test_path_outside_data_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            with self.assertRaises(ValueError):
                artifact_paths(
                    {
                        "id": "40cbc529-0538-4a59-856f-7d32bf0d1af1",
                        "output_dir": "/tmp/not-in-root",
                        "archive_path": None,
                    },
                    root,
                )

    def test_row_delete_then_removes_only_that_task(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            job_id = "40cbc529-0538-4a59-856f-7d32bf0d1af1"
            job_dir = root / "jobs" / job_id
            (job_dir / "output").mkdir(parents=True)
            (job_dir / "output" / "contigs.fa").write_text(">c\nAC\n", encoding="utf-8")
            other = root / "jobs" / "other"
            other.mkdir()
            (other / "keep.txt").write_text("stay", encoding="utf-8")
            cursor = mock.MagicMock()
            cursor.rowcount = 1
            conn = mock.MagicMock()
            conn.cursor.return_value.__enter__.return_value = cursor
            with mock.patch("web.tasks.job_delete.connection") as connection:
                connection.return_value.__enter__.return_value = conn
                remove_owned_job(
                    {
                        "id": job_id,
                        "owner": "demo",
                        "output_dir": str(job_dir / "output"),
                        "archive_path": None,
                    },
                    root,
                )
            cursor.execute.assert_any_call(
                "DELETE FROM jobs WHERE id = %s AND owner = %s",
                (job_id, "demo"),
            )
            self.assertFalse(job_dir.exists())
            self.assertTrue((other / "keep.txt").is_file())


if __name__ == "__main__":
    unittest.main()
