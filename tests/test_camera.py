import io
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from PIL import Image

from housewatch.camera.camera import Camera, CameraError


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
