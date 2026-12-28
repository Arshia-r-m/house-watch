"""What the watcher needs from the parts around it (typing.Protocol).

Any object with these methods will do, whatever its class. That is how the tests
use fakes, and how another camera, detector, describer or channel can be plugged
in without touching the core. The names in quotes are defined elsewhere
(camera.Capture, detect.Detection, core.PersonAlert, ...); nothing is imported
here so that every part can depend on this file alone.
"""
from typing import Protocol


class Camera(Protocol):
    """One camera to look through. Implementation: housewatch.camera."""

    def capture(self, seconds: float, every: float) -> "Capture":
        """Frames for `seconds` s, one every `every` s."""
        ...

    def record(self, seconds: int) -> bytes:
        """`seconds` s of video as MP4 bytes."""
        ...


class Detector(Protocol):
    """Finds people in a photo. Implementation: housewatch.detect."""

    def detect(self, img) -> "list[Detection]":
        """People in `img`, most confident first."""
        ...


class Describer(Protocol):
    """Verifies detections and describes the photo. Implementation: housewatch.describe."""

    def describe(self, img, boxes=None, timeout: float | None = None) -> "Description":
        """A verdict (person_present) and a text; raise when there is no usable verdict."""
        ...


class Notifier(Protocol):
    """Where the core sends events. Implementation: housewatch.notify.telegram.

    `by` is whatever the controller passed to enable/disable/request_check
    (for Telegram: a members.Person). The core only ever uses str(by).
    """

    def started(self, enabled: bool): ...

    def watching_changed(self, enabled: bool, by): ...

    def person_alert(self, alert: "PersonAlert"):
        """Send at once. Return a reference that is passed to person_description."""

    def person_description(self, ref, text: str | None, error: str | None): ...

    def all_clear(self, period: "Period", end: float): ...

    def camera_failing(self, error: str | None): ...

    def camera_recovered(self): ...

    def manual_result(self, result: "CheckResult", by):
        """Result of a requested check, with result.video when recording worked.
        (If a person was found, person_alert has already gone to everyone.)"""
