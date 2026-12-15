"""配对推断 unit tests."""

from __future__ import annotations

import unittest

from web.intake.fastq_pairing import (
    classify_mate,
    default_sample_id,
    infer_pairs,
    sample_id_valid,
    strip_fastq_extension,
)


class FastqPairingTests(unittest.TestCase):
    def test_strip_extensions(self):
        self.assertEqual(strip_fastq_extension("a.fastq.gz"), "a")
        self.assertEqual(strip_fastq_extension("a.fq.gz"), "a")
        self.assertEqual(strip_fastq_extension("a.fastq"), "a")
        self.assertEqual(strip_fastq_extension("a.fq"), "a")
        self.assertIsNone(strip_fastq_extension("a.txt"))

    def test_classify_vendor_shapes(self):
        self.assertEqual(
            classify_mate("Sample_S1_L001_R1_001"),
            ("Sample_S1_L001", "R1"),
        )
        self.assertEqual(classify_mate("Sample_L01_11_R2_001"), ("Sample_L01_11", "R2"))
        self.assertEqual(classify_mate("Sample_R1"), ("Sample", "R1"))
        self.assertEqual(classify_mate("SRR12345678_1"), ("SRR12345678", "R1"))
        self.assertEqual(classify_mate("ERR12345678_2"), ("ERR12345678", "R2"))

    def test_infer_pairs_sorted_and_multi_lane_separate(self):
        names = [
            "B_S1_L002_R2_001.fastq.gz",
            "B_S1_L002_R1_001.fastq.gz",
            "A_S1_L001_R1_001.fastq.gz",
            "A_S1_L001_R2_001.fastq.gz",
        ]
        result = infer_pairs(names)
        self.assertEqual(len(result.pairs), 2)
        self.assertEqual(result.pairs[0].sample_id, "A_S1_L001")
        self.assertEqual(result.pairs[1].sample_id, "B_S1_L002")
        self.assertEqual(result.unpaired, ())
        self.assertEqual(result.ambiguous, ())

    def test_unpaired_and_ambiguous(self):
        result = infer_pairs(
            [
                "Only_R1.fastq.gz",
                "Dup_R1.fq.gz",
                "Dup_R1_001.fq.gz",
                "Dup_R2.fq.gz",
                "notes.txt",
            ]
        )
        self.assertEqual(result.pairs, ())
        self.assertIn("Only_R1.fastq.gz", result.unpaired)
        self.assertIn("notes.txt", result.unpaired)
        self.assertTrue(any(name.startswith("Dup_") for name in result.ambiguous))

    def test_sample_id_helpers(self):
        self.assertTrue(sample_id_valid(default_sample_id("Sample_S1_L001")))
        self.assertFalse(sample_id_valid(""))
        self.assertFalse(sample_id_valid("bad id"))

    def test_js_parity_golden_cases(self):
        """Golden cases for infer_pairs (browser uses POST /api/pairing/infer)."""
        cases = [
            (
                [
                    "Sample_S1_L001_R1_001.fastq.gz",
                    "Sample_S1_L001_R2_001.fastq.gz",
                    "Sample_R1.fq.gz",
                    "Sample_R2.fq.gz",
                    "SRR1_1.fastq.gz",
                    "SRR1_2.fastq.gz",
                ],
                ["Sample", "Sample_S1_L001", "SRR1"],
            ),
        ]
        for names, expected_ids in cases:
            result = infer_pairs(names)
            self.assertEqual([p.sample_id for p in result.pairs], expected_ids)


if __name__ == "__main__":
    unittest.main()
