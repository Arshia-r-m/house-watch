"""Regression tests for settings validation and the camera preflight."""
import io
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler

from PIL import Image

from housewatch import cli
from housewatch.camera import Camera, Capture
from housewatch.config import Settings, SettingsError, load_settings


class ConfigValidationTests(unittest.TestCase):
    def test_invalid_values_exit_without_echoing_input(self):
        cases = {
            "CHECK_INTERVAL": "0",
            "CAPTURE_SECONDS": "-1",
            "DETECTOR_THREADS": "0",
            "FRAME_EVERY": "0",
            "LLM_EXTRA_BODY": "[]",
            "SUMMARY_INTERVAL": "not-a-number",
            "MIN_CONF": "nan",
            "DARK_LEVEL": "256",
            "KEEP_ALERT_DAYS": "-1",
        }
        for name, value in cases.items():
            with self.subTest(name=name):
                with self.assertRaisesRegex(SettingsError, f"^{name}") as caught:
                    load_settings({name: value})
                if value == "not-a-number":
                    self.assertNotIn(value, str(caught.exception))


class CameraPreflightTests(unittest.TestCase):
    def test_check_does_not_load_detector_or_use_telegram(self):
        with patch.object(cli, "load_settings", return_value=Settings(stream="hall")), \
             patch.object(cli, "build_camera") as camera, \
             patch.object(cli, "PersonDetector") as detector, \
             patch.object(cli, "TelegramAPI") as telegram:
            camera.return_value.grab.return_value = Image.new("RGB", (20, 10))
            self.assertEqual(cli.main(["--check-camera"]), 0)
        camera.return_value.grab.assert_called_once_with()
        detector.assert_not_called()
        telegram.assert_not_called()

    def test_unavailable_authenticated_snapshot_fails_preflight(self):
        camera = Mock()
        camera.grab.side_effect = HTTPError("https://camera.test", 401, "", {}, io.BytesIO())
        with patch.object(cli.log, "error") as error_log:
            self.assertEqual(cli.check_camera(camera), 1)
        self.assertEqual(error_log.call_args.args[1], 401)

    def test_once_fails_for_capture_with_no_usable_frames(self):
        camera = Mock(**{"capture.return_value": Capture(dark=2)})
        detector = Mock()
        with patch.object(cli.log, "error"):
            self.assertEqual(cli.test_once(Settings(), (camera, detector, None), describe=False), 1)
        detector.detect.assert_not_called()

    def test_redirected_snapshot_and_clip_requests_do_not_carry_credentials(self):
        jpeg = io.BytesIO()
        Image.new("RGB", (20, 10)).save(jpeg, "JPEG")
        camera = Camera("https://camera.test", "viewer", "fixture-password", "hall")
        responses = [io.BytesIO(jpeg.getvalue()), io.BytesIO(b"fixture video")]
        with patch("urllib.request.urlopen", side_effect=responses) as send:
            camera.grab()
            camera.record(5)
        for call in send.call_args_list:
            request = call.args[0]
            self.assertTrue(request.has_header("Authorization"))
            redirected = HTTPRedirectHandler().redirect_request(
                request, None, 302, "Found", {}, "https://other.test/media",
            )
            self.assertFalse(redirected.has_header("Authorization"))
