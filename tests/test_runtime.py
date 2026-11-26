"""Tests for what the watcher needs from its container (not from the code).

Times in messages come from the TZ setting, which needs the timezone database
inside the image. The python:-slim images have not always shipped it, so this
fails loudly if a base image update drops it.
"""
import os
import time
import unittest
from datetime import datetime, timedelta


class RuntimeTests(unittest.TestCase):
    def test_image_has_the_timezone_database(self):
        self.assertTrue(os.path.isdir("/usr/share/zoneinfo"),
                        "no tzdata in this image: times in messages would be UTC")

    def test_times_follow_the_TZ_setting(self):
        os.environ["TZ"] = "Asia/Tokyo"
        time.tzset()
        try:
            offset = datetime.now().astimezone().utcoffset()
        finally:
            os.environ.pop("TZ", None)
            time.tzset()
        self.assertEqual(offset, timedelta(hours=9))


if __name__ == "__main__":
    unittest.main()
