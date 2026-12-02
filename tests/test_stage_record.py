"""Stage record atomic writes and cross-process locking."""

import json
import multiprocessing
import tempfile
import unittest
from pathlib import Path

from scripts.stage_record import StageRecord, load_stage_record


def _finish_stage(path_str: str, stage_id: str) -> None:
    record = StageRecord(Path(path_str), ["spades", "megahit"], resume=True)
    record.start(stage_id)
    record.finish(stage_id, state="done")


class StageRecordWriteTests(unittest.TestCase):
    def test_concurrent_finish_leaves_valid_json(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "stages.json"
            StageRecord(path, ["spades", "megahit"])
            targets = ("fastp", "spades", "spades:quast:original", "megahit")
            with multiprocessing.Pool(4) as pool:
                pool.starmap(_finish_stage, [(str(path), stage_id) for stage_id in targets])
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("stages", data)
            done = {stage["id"] for stage in data["stages"] if stage.get("state") == "done"}
            for stage_id in targets:
                self.assertIn(stage_id, done)
            self.assertFalse(path.with_suffix(".json.tmp").exists())

    def test_reload_merges_disk_before_finish(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "stages.json"
            first = StageRecord(path, ["megahit"])
            first.start("fastp")
            first.finish("fastp", state="done")
            second = StageRecord(path, ["megahit"], resume=True)
            second.start("megahit")
            second.finish("megahit", state="done")
            loaded = load_stage_record(path)
            by_id = {stage["id"]: stage["state"] for stage in loaded["stages"]}
            self.assertEqual(by_id.get("fastp"), "done")
            self.assertEqual(by_id.get("megahit"), "done")


if __name__ == "__main__":
    multiprocessing.set_start_method("spawn", force=True)
    unittest.main()