import datetime as dt
import io
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from scripts.fetch_observed import (
    fill_recent_noaa_kp, fill_recent_protons, observed_protons,
)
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


def _samples(start, fluxes):
    t0 = dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc)
    return [(t0 + dt.timedelta(minutes=5 * i), f, "18")
            for i, f in enumerate(fluxes)]


class ProtonFluxTests(unittest.TestCase):
    day = dt.date(2026, 12, 30)

    def test_quiet_full_day_is_no_event(self):
        values = observed_protons(self.day, _samples("2026-12-30T00:00", [0.3] * 288))
        self.assertIs(values["proton_event_s1plus"], False)
        self.assertEqual(values["goes_proton_satellite"], "18")

    def test_three_samples_make_an_event_two_do_not(self):
        for n, expected in ((2, False), (3, True)):
            flux = [0.3] * (288 - n) + [10.0] * n
            values = observed_protons(self.day, _samples("2026-12-30T00:00", flux))
            self.assertIs(values["proton_event_s1plus"], expected)

    def test_run_crossing_midnight_counts_for_both_days(self):
        s = _samples("2026-12-29T23:50", [20.0, 20.0, 20.0])
        for day in (dt.date(2026, 12, 29), self.day):
            self.assertIs(observed_protons(day, s)["proton_event_s1plus"], True)

    def test_incomplete_quiet_day_stays_blank(self):
        self.assertIsNone(observed_protons(self.day, _samples("2026-12-30T00:00", [0.3] * 100)))

    def test_fill_replaces_legacy_label(self):
        rows = [{"date": "2026-12-30", "proton_event_s1plus": "True"}]
        self.assertEqual(fill_recent_protons(rows, _samples("2026-12-30T00:00", [0.3] * 288)), 1)
        self.assertIs(rows[0]["proton_event_s1plus"], False)


if __name__ == "__main__":
    unittest.main()
