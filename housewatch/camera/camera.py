"""Camera sources and their shared frame sampler."""
import base64
import hashlib
import io
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image


@dataclass
class Capture:
    """What one look through the camera produced."""
    frames: list = field(default_factory=list)  # [(time "HH:MM:SS", PIL image)]
    dark: int = 0                               # frames too dark to use
    error: str | None = None                    # last error, if any request failed


class CameraError(RuntimeError):
    """A camera failure with a message safe to show to operators."""


class SamplingCamera:
    def __init__(self, dark_level):
        self.dark_level = dark_level
        self.detect_stale_frames = False
        self._last_frame = None

    def record(self, seconds):
        raise CameraError("this source supports snapshots only")

    def capture(self, seconds, every):
        """A frame every `every` s for `seconds` s."""
        cap = Capture()
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            t0 = time.monotonic()
            try:
                img = self.grab()
                stale = False
                if self.detect_stale_frames:
                    signature = (img.size, hashlib.blake2s(img.tobytes()).digest())
                    stale = signature == self._last_frame
                    self._last_frame = signature
                if stale:
                    cap.error = "camera repeated an identical frame; coverage is incomplete"
                elif np.asarray(img.convert("L")).mean() < self.dark_level:
                    cap.dark += 1
                else:
                    cap.frames.append((datetime.now().strftime("%H:%M:%S"), img))
            except CameraError as error:
                cap.error = str(error)
            now = time.monotonic()
            time.sleep(max(0.0, min(end - now, every - (now - t0))))
        return cap


def decode_frame(data, formats=("JPEG", "PNG")):
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in formats or img.width * img.height > 16_000_000:
                raise CameraError("camera returned an unsupported frame format or size")
            return img.convert("RGB")
    except (OSError, Image.DecompressionBombError):
        raise CameraError("camera did not return a readable " + "/".join(formats)) from None


class Camera(SamplingCamera):
    def __init__(self, url, user, password, stream, dark_level=12):
        super().__init__(dark_level)
        validate_http_url(url, "GO2RTC_URL")
        url = url.rstrip("/")
        self.url = f"{url}/api/frame.jpeg?src={urllib.parse.quote(stream, safe='')}"
        self.clip_url = f"{url}/api/stream.mp4?src={urllib.parse.quote(stream, safe='')}&video=h264"
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        self.authorization = f"Basic {token}" if user or password else None

    def grab(self):
        """One frame as a PIL image. go2rtc starts the webcam on demand."""
        data = self._fetch(self.url, "/api/frame.jpeg", timeout=15, limit=10_000_000)
        return decode_frame(data, ("JPEG",))

    def record(self, seconds):
        """`seconds` of video as MP4 bytes (H.264, no sound; ~0.85 MB/s at 720p)."""
        return self._fetch(f"{self.clip_url}&duration={int(seconds)}", "/api/stream.mp4",
                           timeout=seconds + 30, limit=45_000_000)

    def _fetch(self, url, endpoint, *, timeout, limit):
        try:
            req = urllib.request.Request(url)
            if self.authorization:
                req.add_unredirected_header("Authorization", self.authorization)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read(limit + 1)
        except urllib.error.HTTPError as error:
            with error:
                if error.code in (401, 403):
                    detail = "check GO2RTC_USER, GO2RTC_PASSWORD and the API policy"
                elif error.code == 404:
                    detail = ("check STREAM" if error.read(64).strip() == b"stream not found"
                              else "check the endpoint and go2rtc allow_paths")
                else:
                    detail = "check go2rtc and the camera source"
                raise CameraError(f"go2rtc {endpoint}: HTTP {error.code}; {detail}") from None
        except (OSError, ValueError):
            raise CameraError(f"go2rtc {endpoint}: request failed; check GO2RTC_URL and connectivity") from None
        if not data or len(data) > limit:
            raise CameraError(f"go2rtc {endpoint}: response empty or larger than {limit} bytes")
        return data


class SnapshotCamera(SamplingCamera):
    def __init__(self, url, dark_level):
        super().__init__(dark_level)
        validate_http_url(url, "CAMERA_SOURCE")
        self.url = url

    def grab(self):
        try:
            with urllib.request.urlopen(self.url, timeout=15) as response:
                data = response.read(10_000_001)
        except urllib.error.HTTPError as error:
            with error:
                raise CameraError(f"snapshot server returned HTTP {error.code}") from None
        except (OSError, ValueError):
            raise CameraError("snapshot request failed; check CAMERA_SOURCE") from None
        if len(data) > 10_000_000:
            raise CameraError("snapshot response is too large")
        return decode_frame(data)


class FileCamera(SamplingCamera):
    def __init__(self, path, dark_level):
        super().__init__(dark_level)
        self.path = Path(path)

    def grab(self):
        try:
            if not self.path.is_file():
                raise OSError
            with self.path.open("rb") as handle:
                data = handle.read(10_000_001)
        except OSError:
            raise CameraError("cannot read the fixture file; check CAMERA_SOURCE and its mount") from None
        if len(data) > 10_000_000:
            raise CameraError("fixture is too large")
        return decode_frame(data)


def validate_http_url(url, setting):
    try:
        parsed = urllib.parse.urlsplit(url)
        if (parsed.scheme in ("http", "https") and parsed.hostname
                and parsed.username is None and parsed.password is None and not parsed.fragment):
            return
    except ValueError:
        pass
    raise CameraError(f"{setting} must be an HTTP(S) URL without embedded login credentials")


def build_camera(settings):
    source = settings.camera_source
    if source.startswith(("http://", "https://")):
        camera = SnapshotCamera(source, settings.dark_level)
        camera.detect_stale_frames = settings.detect_stale_frames
        return camera
    if source.startswith("file:///"):
        return FileCamera(urllib.parse.unquote(source[len("file://"):]), settings.dark_level)
    if source:
        raise CameraError("CAMERA_SOURCE must be an HTTP(S) snapshot URL or file:///absolute/path")
    if not settings.stream:
        raise CameraError("set STREAM for go2rtc or use CAMERA_SOURCE")
    camera = Camera(settings.go2rtc_url, settings.go2rtc_user, settings.go2rtc_password,
                    settings.stream, settings.dark_level)
    camera.detect_stale_frames = settings.detect_stale_frames
    return camera
