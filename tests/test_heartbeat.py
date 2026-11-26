"""Tests for the heartbeat behind the Compose healthcheck."""
import os
import tempfile
import time
import unittest
from pathlib import Path

from housewatch import heartbeat


class HeartbeatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "heartbeat"
        self.beat = heartbeat.Heartbeat(self.file)

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_heartbeat_is_unhealthy(self):
        self.assertEqual(self.beat.check(max_age=60), 1)

    def test_fresh_heartbeat_is_healthy(self):
        self.beat.touch()
        self.assertEqual(self.beat.check(max_age=60), 0)

    def test_old_heartbeat_is_unhealthy(self):
        self.beat.touch()
        self.assertEqual(self.beat.check(max_age=60, now=time.time() + 61), 1)

    def test_touch_never_raises_when_the_file_cannot_be_written(self):
        heartbeat.Heartbeat(Path(self.tmp.name) / "no-such-dir" / "heartbeat").touch()

    def test_failed_heartbeat_stays_unhealthy_even_when_touched(self):
        self.beat.touch()
        self.beat.fail()
        self.beat.touch()
        self.assertEqual(self.beat.check(max_age=60), 1)

    def test_max_age_covers_a_full_check_interval(self):
        os.environ.update(CHECK_INTERVAL="600", CAPTURE_SECONDS="30")
        try:
            self.assertGreaterEqual(heartbeat.max_age(), 630)
        finally:
            os.environ.pop("CHECK_INTERVAL"), os.environ.pop("CAPTURE_SECONDS")


if __name__ == "__main__":
    unittest.main()
