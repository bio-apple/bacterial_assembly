"""Overview read model: daily buckets, chart geometry and status distribution."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timezone

from web.read_models.overview_read import bar_chart, bucket_daily, status_distribution


class BucketDailyTests(unittest.TestCase):
    def test_fills_missing_days_with_zero_and_counts_iso_text(self):
        today = date(2026, 12, 15)
        noon = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
        series = bucket_daily(
            [noon, "2026-12-14T12:30:00.000Z", datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)],
            today=today,
            days=14,
        )
        self.assertEqual(len(series), 14)
        self.assertEqual(series[0]["date"], "2026-12-02")
        self.assertEqual(series[-1]["date"], "2026-12-15")
        counts = {item["date"]: item["count"] for item in series}
        self.assertEqual(sum(counts.values()), 3)
        self.assertEqual(counts["2026-12-14"], 2)
        self.assertEqual(counts["2026-12-15"], 1)

    def test_ignores_jobs_outside_the_window(self):
        series = bucket_daily(
            [datetime(2026, 1, 1, tzinfo=timezone.utc)], today=date(2026, 12, 15), days=14
        )
        self.assertEqual(sum(item["count"] for item in series), 0)


class BarChartTests(unittest.TestCase):
    def test_geometry_scales_to_peak_and_marks_empty_days(self):
        series = [
            {"date": "2026-12-14", "label": "12-14", "count": 0},
            {"date": "2026-12-15", "label": "12-15", "count": 4},
        ]
        chart = bar_chart(series)
        self.assertEqual(chart["total"], 4)
        self.assertEqual(chart["peak"], 4)
        empty, full = chart["bars"]
        self.assertTrue(empty["empty"])
        self.assertEqual(empty["height"], 2)
        self.assertGreater(full["height"], empty["height"])
        self.assertLess(full["y"] + full["height"], chart["baseline"] + 0.01)

    def test_all_zero_series_has_no_peak(self):
        chart = bar_chart([{"date": "d", "label": "l", "count": 0}])
        self.assertEqual(chart["total"], 0)
        self.assertEqual(chart["peak"], 0)


class StatusDistributionTests(unittest.TestCase):
    def test_segments_cover_one_hundred_and_skip_empty_statuses(self):
        view = status_distribution({"queued": 1, "succeeded": 3, "failed": 0})
        self.assertEqual(view["total"], 4)
        self.assertEqual([seg["status"] for seg in view["segments"]], ["queued", "succeeded"])
        self.assertAlmostEqual(sum(seg["width"] for seg in view["segments"]), 100, places=1)
        self.assertEqual(view["segments"][0]["x"], 0)
        self.assertEqual(view["segments"][1]["percent"], 75)

    def test_no_jobs_has_no_segments(self):
        self.assertEqual(status_distribution({}), {"total": 0, "segments": []})


if __name__ == "__main__":
    unittest.main()

# Keep overview_read tests in this module; step progress lives next to them in CI discover.
