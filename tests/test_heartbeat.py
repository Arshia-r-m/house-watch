"""Tests for the heartbeat behind the Compose healthcheck."""
import os
import tempfile
import time
import unittest
from pathlib import Path

import heartbeat


class HeartbeatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "heartbeat"
        self.old, heartbeat.HEARTBEAT = heartbeat.HEARTBEAT, self.file

    def tearDown(self):
        heartbeat.HEARTBEAT = self.old
        self.tmp.cleanup()

    def test_no_heartbeat_is_unhealthy(self):
        self.assertEqual(heartbeat.check(max_age=60), 1)

    def test_fresh_heartbeat_is_healthy(self):
        heartbeat.touch()
        self.assertEqual(heartbeat.check(max_age=60), 0)

    def test_old_heartbeat_is_unhealthy(self):
        heartbeat.touch()
        self.assertEqual(heartbeat.check(max_age=60, now=time.time() + 61), 1)

    def test_touch_never_raises_when_the_file_cannot_be_written(self):
        heartbeat.HEARTBEAT = Path(self.tmp.name) / "no-such-dir" / "heartbeat"
        heartbeat.touch()  # must not raise

    def test_max_age_covers_a_full_check_interval(self):
        os.environ.update(CHECK_INTERVAL="600", CAPTURE_SECONDS="30")
        try:
            self.assertGreaterEqual(heartbeat.max_age(), 630)
        finally:
            os.environ.pop("CHECK_INTERVAL"), os.environ.pop("CAPTURE_SECONDS")


if __name__ == "__main__":
    unittest.main()
