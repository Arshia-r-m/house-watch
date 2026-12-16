import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from housewatch import cli
from housewatch.config import Settings, SettingsError, load_settings
from housewatch.notify.text import FanoutNotifier, TextNotifier


class TextNotifierTests(unittest.TestCase):
    def test_bad_telegram_token_does_not_disable_configured_text_channel(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(data_dir=Path(directory), telegram_bot_token="fixture",
                                ntfy_url="https://example.test/topic")
            with patch.object(cli, "verify_token", return_value=False), \
                 patch.object(cli, "Watcher") as watcher, patch.object(cli, "TelegramBot") as bot:
                watcher.return_value.check_interval = settings.check_interval
                cli.serve(settings, (Mock(), Mock(), Mock()))
        watcher.return_value.run_forever.assert_called_once_with()
        bot.assert_not_called()
        notifier = watcher.call_args.args[3]
        self.assertEqual(len(notifier.sinks), 1)
        self.assertIsInstance(notifier.sinks[0], TextNotifier)

    def test_ntfy_sends_text_and_never_sends_the_photo_or_description(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO()) as send:
            sink = TextNotifier("https://example.test/topic", token="token")
            sink.person_alert(Mock(seen_at="02:23:00", camera_name="", photo=b"private frame"))
            sink.person_description(None, "private description", None)
            sink.manual_result(Mock(), Mock())
        send.assert_called_once()
        request = send.call_args.args[0]
        self.assertEqual(request.data, b"Person detected at 02:23:00.")
        self.assertEqual(request.unredirected_hdrs["Authorization"], "Bearer token")

    def test_webhook_does_not_include_the_raw_camera_error(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO()) as send:
            TextNotifier("http://localhost:1234/hook", webhook=True).camera_failing("secret path")
        body = json.loads(send.call_args.args[0].data)
        self.assertEqual(body, {"event": "camera_failing", "message": "Camera checks are failing."})

    def test_bearer_token_requires_https(self):
        with self.assertRaisesRegex(SettingsError, "requires HTTPS") as error:
            load_settings({"NTFY_URL": "http://localhost:80/topic", "NTFY_TOKEN": "private"})
        self.assertNotIn("private", str(error.exception))

    def test_fanout_preserves_references_and_isolates_channel_failures(self):
        first = Mock(**{"person_alert.side_effect": TimeoutError("private endpoint")})
        second = Mock(**{"person_alert.return_value": "ref"})
        sink = FanoutNotifier(first, second)
        alert = Mock()
        with self.assertLogs("house-watch", "WARNING") as captured:
            refs = sink.person_alert(alert)
        self.assertNotIn("private endpoint", str(captured.output))
        sink.person_description(refs, "description", None)
        second.person_description.assert_called_once_with("ref", "description", None)
