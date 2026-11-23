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
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        self.headers = {"Authorization": f"Basic {token}"}
        self.dark_level = dark_level

    def grab(self):
        """One frame as a PIL image. go2rtc starts the webcam on demand."""
        req = urllib.request.Request(self.url, headers=self.headers)
        with urllib.request.urlopen(req, timeout=15) as r:
            return Image.open(io.BytesIO(r.read())).convert("RGB")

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
