"""Optional sample and sequencing text, without a database."""

import unittest

from web.intake.sample_profile import parse_batch_note, parse_sample_profile


class SampleProfileTests(unittest.TestCase):
    def test_blank_text_is_absent_and_date_is_parsed(self):
        profile = parse_sample_profile(
            {
                "display_name": "  一号  ",
                "species_name": " ",
                "strain_code": "",
                "sample_type": "",
                "submitter": "",
                "notes": "",
                "collected_on": "2026-03-01",
            }
        )
        self.assertEqual(profile["display_name"], "一号")
        self.assertIsNone(profile["species_name"])
        self.assertEqual(profile["collected_on"].isoformat(), "2026-03-01")
        self.assertEqual(parse_batch_note({"batch_label": "", "platform": " Illumina "})["platform"], "Illumina")

    def test_bad_date_and_overlong_text_are_rejected(self):
        with self.assertRaises(ValueError):
            parse_sample_profile({"collected_on": "2026/03/01"})
        with self.assertRaises(ValueError):
            parse_sample_profile({"notes": "字" * 501, "collected_on": ""})


if __name__ == "__main__":
    unittest.main()
