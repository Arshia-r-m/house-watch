import unittest
from datetime import datetime

from housewatch.config import SettingsError, load_settings
from housewatch.core.schedule import in_window, parse_window


class ScheduleTests(unittest.TestCase):
    def test_disabled_by_default(self):
        self.assertTrue(in_window(parse_window("")))

    def test_start_inclusive_end_exclusive(self):
        window = parse_window("09:00-17:00")
        self.assertTrue(in_window(window, datetime(2026, 11, 26, 9)))
        self.assertFalse(in_window(window, datetime(2026, 11, 26, 17)))

    def test_midnight_wrap(self):
        window = parse_window("21:30-06:00")
        for hour, expected in [(2, True), (10, False), (22, True)]:
            with self.subTest(hour=hour):
                self.assertEqual(in_window(window, datetime(2026, 11, 26, hour)), expected)

    def test_bad_or_empty_window_rejected(self):
        for value in ("11:00-11:00", "00:00-24:00", "8-5"):
            with self.subTest(value=value), self.assertRaisesRegex(SettingsError, "WATCH_SCHEDULE"):
                load_settings({"WATCH_SCHEDULE": value})
