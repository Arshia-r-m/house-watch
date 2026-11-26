"""Tests for what happens before the service starts: is the bot token accepted?"""
import unittest

from housewatch import cli
from housewatch.notify.telegram import TelegramAuthError, TelegramError


class BotAPI:
    """Answers getMe like Telegram would for the case it was built for."""

    def __init__(self, ok=True, unreachable=False):
        self.ok, self.unreachable = ok, unreachable

    def get_me(self):
        if self.unreachable:
            raise TelegramError("getMe", "[Errno -2] Name or service not known")
        if not self.ok:
            raise TelegramAuthError("getMe", "HTTP 401 Unauthorized")
        return {"id": 1, "is_bot": True, "username": "house_watch_bot", "first_name": "Bot"}


class VerifyTokenTests(unittest.TestCase):
    def test_accepted_token_logs_the_bot_and_returns_true(self):
        with self.assertLogs("house-watch", "INFO") as logs:
            self.assertTrue(cli.verify_token(BotAPI()))
        self.assertIn("@house_watch_bot", logs.output[0])

    def test_rejected_token_is_logged_once_and_returns_false(self):
        api = BotAPI(ok=False)
        with self.assertLogs("house-watch", "ERROR") as logs:
            self.assertFalse(cli.verify_token(api))
        self.assertIn("HTTP 401", logs.output[0])
        self.assertIn(".env", logs.output[0], "the message must say where to fix it")
        self.assertEqual(len(logs.output), 1)

    def test_network_problem_is_only_a_warning(self):
        api = BotAPI(unreachable=True)
        with self.assertLogs("house-watch", "WARNING") as logs:
            self.assertTrue(cli.verify_token(api))
        self.assertIn("cannot reach Telegram", logs.output[0])


if __name__ == "__main__":
    unittest.main()
