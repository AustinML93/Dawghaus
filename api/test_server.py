"""Run: cd api && python3 -m unittest test_server"""
import unittest
from unittest import mock
import server


class SeasonCountTest(unittest.TestCase):
    STATE = {"total": 65, "days": {"2026-09-04": 60, "2027-02-01": 5}}

    def count(self, day):
        with mock.patch.object(server, "state", self.STATE), mock.patch.object(server, "today", lambda: day):
            s = server.snapshot()
        return s["season"], s["total"]

    def test_offseason_still_counts_last_season(self):
        self.assertEqual(self.count("2027-06-30"), (65, 65))

    def test_new_season_starts_at_zero_and_keeps_the_total(self):
        self.assertEqual(self.count("2027-07-01"), (0, 65))


if __name__ == "__main__":
    unittest.main()
