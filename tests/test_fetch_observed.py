import datetime as dt
import unittest

from scripts.fetch_observed import fill_recent_noaa_kp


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


if __name__ == "__main__":
    unittest.main()
