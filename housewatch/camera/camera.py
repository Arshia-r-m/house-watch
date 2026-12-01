"""Getting frames from the webcam, through go2rtc's snapshot endpoint."""
import base64
import io
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
from PIL import Image


@dataclass
class Capture:
    """What one look through the camera produced."""
    frames: list = field(default_factory=list)  # [(time "HH:MM:SS", PIL image)]
    dark: int = 0                               # frames too dark to use
    error: str | None = None                    # last error, if any request failed


class Camera:
    def __init__(self, url, user, password, stream, dark_level=12):
        self.url = f"{url}/api/frame.jpeg?src={urllib.parse.quote(stream)}"
        self.clip_url = f"{url}/api/stream.mp4?src={urllib.parse.quote(stream)}&video=h264"
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        self.authorization = f"Basic {token}" if user or password else None
        self.dark_level = dark_level

    def grab(self):
        """One frame as a PIL image. go2rtc starts the webcam on demand."""
        return Image.open(io.BytesIO(self._fetch(self.url, timeout=15))).convert("RGB")

    def record(self, seconds):
        """`seconds` of video as MP4 bytes (H.264, no sound; ~0.85 MB/s at 720p)."""
        return self._fetch(f"{self.clip_url}&duration={int(seconds)}", timeout=seconds + 30)

    def _fetch(self, url, *, timeout):
        req = urllib.request.Request(url)
        if self.authorization:
            req.add_unredirected_header("Authorization", self.authorization)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()

    def capture(self, seconds, every):
        """A frame every `every` s for `seconds` s."""
        cap = Capture()
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            t0 = time.monotonic()
            try:
                img = self.grab()
                if np.asarray(img.convert("L")).mean() < self.dark_level:
                    cap.dark += 1  # black warm-up frame, or the room is dark
                else:
                    cap.frames.append((datetime.now().strftime("%H:%M:%S"), img))
            except Exception as e:  # noqa: BLE001 - keep trying for the whole window
                cap.error = f"{type(e).__name__}: {e}"
            time.sleep(max(0.0, every - (time.monotonic() - t0)))
        return cap
