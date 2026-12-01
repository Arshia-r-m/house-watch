import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from PIL import Image

from housewatch.camera.camera import Camera, CameraError, build_camera
from housewatch.config import Settings


class CameraHTTPTests(unittest.TestCase):
    def setUp(self):
        self.camera = Camera("http://go2rtc:1984", "user", "test-secret", "front door")

    def test_decodes_a_jpeg(self):
        buf = io.BytesIO()
        Image.new("RGB", (64, 32)).save(buf, "JPEG")
        with patch("urllib.request.urlopen", return_value=io.BytesIO(buf.getvalue())):
            self.assertEqual(self.camera.grab().size, (64, 32))

    def test_rejects_non_image_response(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b"not a jpeg")):
            with self.assertRaisesRegex(CameraError, "readable JPEG"):
                self.camera.grab()

    def test_distinguishes_missing_stream_from_missing_path(self):
        for body, hint in [(b"stream not found\n", "check STREAM"),
                           (b"404 page not found\n", "allow_paths")]:
            with self.subTest(body=body):
                error = HTTPError("http://example", 404, "", {}, io.BytesIO(body))
                with patch("urllib.request.urlopen", side_effect=error):
                    with self.assertRaisesRegex(CameraError, hint):
                        self.camera.grab()

    def test_bounded_read(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b"12345")):
            with self.assertRaisesRegex(CameraError, "larger than"):
                self.camera._fetch(self.camera.url, "/api/frame.jpeg", timeout=1, limit=3)


class AlternativeSourceTests(unittest.TestCase):
    def test_identical_live_frames_mark_coverage_incomplete_when_enabled(self):
        camera = build_camera(Settings(stream="webcam", detect_stale_frames=True))
        frame = Image.new("RGB", (40, 30), "white")
        with patch.object(camera, "grab", return_value=frame):
            first = camera.capture(0.05, 1)
            repeated = camera.capture(0.05, 1)
        self.assertEqual(len(first.frames), 1)
        self.assertFalse(repeated.frames)
        self.assertIn("identical frame", repeated.error)

    def test_snapshot_takes_priority_over_go2rtc(self):
        source = build_camera(Settings(camera_source="https://example.test/frame", stream="legacy"))
        buf = io.BytesIO()
        Image.new("RGB", (40, 30), "white").save(buf, "PNG")
        with patch("urllib.request.urlopen", return_value=io.BytesIO(buf.getvalue())) as request:
            self.assertEqual(source.grab().size, (40, 30))
            request.assert_called_once_with("https://example.test/frame", timeout=15)
        with self.assertRaisesRegex(CameraError, "snapshots only"):
            source.record(20)

    def test_demo_file_goes_through_the_shared_sampler(self):
        with tempfile.TemporaryDirectory() as directory:
            photo = Path(directory) / "demo frame.png"
            Image.new("RGB", (40, 30), "white").save(photo)
            source = build_camera(Settings(camera_source=photo.as_uri()))
            capture = source.capture(0.15, 0.5)
        self.assertIsNone(capture.error)
        self.assertEqual([image.size for _, image in capture.frames], [(40, 30)])

    def test_unsupported_scheme_does_not_echo_credentials(self):
        with self.assertRaisesRegex(CameraError, "^CAMERA_SOURCE must be") as error:
            build_camera(Settings(camera_source="rtsp://secret@example.test"))
        self.assertNotIn("secret", str(error.exception))
