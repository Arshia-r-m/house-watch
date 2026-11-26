import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock

from housewatch.config import Settings
from housewatch.camera.camera import build_camera
from housewatch.doctor import run_doctor


class DoctorTests(unittest.TestCase):
    def test_missing_camera_and_auth_fail_without_preventing_other_checks(self):
        detector = Mock()
        with tempfile.TemporaryDirectory() as path, redirect_stdout(io.StringIO()) as report:
            result = run_doctor(Settings(data_dir=Path(path), describe=False),
                                camera_factory=build_camera, detector_factory=detector,
                                telegram_factory=Mock())
        self.assertEqual(result, 1)
        for line in ("OK   storage", "OK   detector", "FAIL camera", "FAIL Telegram",
                     "SKIP description model"):
            self.assertIn(line, report.getvalue())
        detector.assert_called_once()

    def test_configured_camera_and_auth_pass(self):
        camera = Mock(**{"grab.return_value": Mock(width=640, height=480)})
        with tempfile.TemporaryDirectory() as path, redirect_stdout(io.StringIO()) as report:
            result = run_doctor(Settings(data_dir=Path(path), stream="webcam", describe=False,
                                         telegram_bot_token="dummy-secret"),
                                camera_factory=Mock(return_value=camera), detector_factory=Mock(),
                                telegram_factory=Mock())
        self.assertEqual(result, 0)
        self.assertIn("640×480", report.getvalue())
        self.assertNotIn("dummy-secret", report.getvalue())
