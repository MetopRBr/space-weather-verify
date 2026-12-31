import datetime as dt
import io
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from scripts.fetch_observed import fill_recent_noaa_kp
from scripts import backfill_observed_kp


class FillRecentNoaaKpTests(unittest.TestCase):
    def test_keeps_numeric_values_and_fills_blank_values(self):
        rows = [
            {"date": "2026-12-29", "max_kp": 4.0, "g_category": "Active"},
            {"date": "2026-12-28", "max_kp": 0.0, "g_category": "Quiet"},
            {"date": "2026-12-27", "max_kp": "", "g_category": ""},
        ]
        slots = {
            dt.date.fromisoformat(row["date"]): {
                f"{row['date']}T{hour:02}:00:00Z": 3.0 for hour in range(0, 24, 3)
            }
            for row in rows
        }

        filled = fill_recent_noaa_kp(rows, slots)

        self.assertEqual(filled, 1)
        self.assertEqual(rows[0]["max_kp"], 4.0)
        self.assertEqual(rows[1]["max_kp"], 0.0)
        self.assertEqual(rows[2]["max_kp"], 3.0)
        self.assertEqual(rows[2]["g_category"], "Unsettled")


class BackfillObservedKpTests(unittest.TestCase):
    def test_unavailable_gfz_feeds_leave_observations_unchanged(self):
        stderr = io.StringIO()
        with (
            redirect_stderr(stderr),
            patch.object(backfill_observed_kp, "_download",
                         side_effect=TimeoutError("timed out")),
            patch.object(backfill_observed_kp, "load_observed") as load_observed,
            patch.object(backfill_observed_kp, "save_observed") as save_observed,
        ):
            backfill_observed_kp.main()

        load_observed.assert_not_called()
        save_observed.assert_not_called()
        self.assertIn("no GFZ Kp file available", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
