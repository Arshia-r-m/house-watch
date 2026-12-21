"""Text-only notifications. Never attach images, descriptions, or clips."""
import json
import logging
import urllib.parse
import urllib.request

log = logging.getLogger("house-watch")


def validate_endpoint(url, token="", name="notification URL"):
    try:
        parts = urllib.parse.urlsplit(url)
        if (parts.scheme in ("http", "https") and parts.hostname
                and parts.username is None and parts.password is None
                and not parts.fragment and (not token or parts.scheme == "https")):
            return
    except ValueError:
        pass
    raise ValueError(f"{name} must be an HTTP(S) URL with no embedded credentials; "
                     "a bearer token requires HTTPS")


class TextNotifier:
    def __init__(self, url, *, token="", webhook=False):
        validate_endpoint(url, token)
        self.url, self.token, self.webhook = url, token, webhook

    def _send(self, event, text):
        if self.webhook:
            content = json.dumps({"event": event, "message": text}).encode()
            content_type = "application/json"
        else:
            content, content_type = text.encode(), "text/plain; charset=utf-8"
        request = urllib.request.Request(self.url, data=content,
                                         headers={"Content-Type": content_type})
        if self.token:
            request.add_unredirected_header("Authorization", "Bearer " + self.token)
        with urllib.request.urlopen(request, timeout=5):
            pass

    def started(self, enabled):
        self._send("started", f"House Watch started; monitoring {'on' if enabled else 'off'}.")

    def watching_changed(self, enabled, by):
        self._send("watching_changed", f"Monitoring {'on' if enabled else 'off'}.")

    def person_alert(self, alert):
        location = f" ({alert.camera_name})" if alert.camera_name else ""
        title = "Person detected" if alert.verified else "Possible person detected (unverified)"
        self._send("person_detected", f"{title}{location} at {alert.seen_at}.")

    def person_description(self, ref, text, error):
        pass

    def all_clear(self, period, end):
        if period.dark or period.failed:
            self._send("incomplete_monitoring", "Monitoring coverage was incomplete.")
        else:
            self._send("period_summary", "No person detected in the sampled frames.")

    def camera_failing(self, error):
        self._send("camera_failing", "Camera checks are failing.")

    def camera_recovered(self):
        self._send("camera_recovered", "Camera checks are working again.")

    def manual_result(self, result, by):
        pass


class FanoutNotifier:
    def __init__(self, *sinks):
        self.sinks = sinks

    def _emit(self, method, *args):
        return [self._to(sink, method, args) for sink in self.sinks]

    @staticmethod
    def _to(sink, method, args):
        handler = getattr(sink, method)
        try:
            return handler(*args)
        except Exception as error:
            log.warning("%s %s failed (%s)", type(sink).__name__, method, type(error).__name__)
            return None

    def started(self, enabled):
        self._emit("started", enabled)

    def watching_changed(self, enabled, by):
        self._emit("watching_changed", enabled, by)

    def person_alert(self, alert):
        return self._emit("person_alert", alert)

    def person_description(self, refs, text, error):
        for i, sink in enumerate(self.sinks):
            self._to(sink, "person_description", (refs[i] if refs else None, text, error))

    def all_clear(self, period, end):
        self._emit("all_clear", period, end)

    def camera_failing(self, error):
        self._emit("camera_failing", error)

    def camera_recovered(self):
        self._emit("camera_recovered")

    def manual_result(self, result, by):
        self._emit("manual_result", result, by)
