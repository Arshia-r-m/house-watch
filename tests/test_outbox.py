import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from housewatch.notify.telegram import TelegramError
from housewatch.notify.telegram.outbox import PhotoOutbox


class OutboxTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "outbox.db"
        self.now = 1000
        self.api = Mock()
        self.members = Mock(**{"recipients.return_value": ["42"]})
        self.box = self.open_box()

    def open_box(self):
        return PhotoOutbox(self.path, self.api, self.members, lambda: self.now)

    def test_persists_across_instances_and_clears_after_delivery(self):
        self.assertTrue(self.box.enqueue("42", b"test photo", "caption"))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        reopened = self.open_box()
        self.assertTrue(reopened.deliver_one())
        self.api.photo.assert_called_once_with("42", b"test photo", "caption")
        self.assertEqual(reopened.count(), 0)

    def test_rate_limit_defers_photo_until_retry_after(self):
        self.box.enqueue("42", b"test photo", "caption")
        self.api.photo.side_effect = TelegramError("sendPhoto", "rate limit", code=429, retry_after=20)
        self.box.deliver_one()
        self.box.enqueue("42", b"second photo", "caption")
        self.now += 19
        self.assertFalse(self.box.deliver_one())
        self.now += 1
        self.api.photo.side_effect = None
        self.assertTrue(self.box.deliver_one())
        self.assertEqual(self.api.photo.call_count, 2)
        self.assertEqual(self.box.count(), 1)

    def test_expired_and_revoked_recipients_are_not_sent(self):
        self.box.enqueue("42", b"test photo", "caption")
        self.box.enqueue("100", b"test photo", "caption")
        self.members.recipients.return_value = []
        self.assertTrue(self.box.deliver_one())
        self.now += self.box.KEEP_SECONDS
        self.assertFalse(self.box.deliver_one())
        self.api.photo.assert_not_called()
        self.assertEqual(self.box.count(), 0)

    def test_job_count_is_bounded(self):
        self.box.MAX_JOBS = 1
        self.assertTrue(self.box.enqueue("42", b"test photo", "caption"))
        self.assertFalse(self.box.enqueue("42", b"second photo", "caption"))
