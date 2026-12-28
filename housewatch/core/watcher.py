"""The watching logic: when to look, what counts as an alert, what to report.

Knows nothing about Telegram, or about where frames come from. It reports
events to a Notifier and talks to a Camera, a Detector and a Describer, all
four being protocols (see protocols.py). It is controlled through enable() /
disable() / request_check() / set_check_interval() / status().
"""
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from housewatch.core.protocols import Camera, Describer, Detector, Notifier
from housewatch.core.schedule import in_window, parse_window
from housewatch.imaging import annotate, to_jpeg

log = logging.getLogger("house-watch")


# ---- results and events -----------------------------------------------------
@dataclass
class CheckResult:
    """Outcome of one look through the camera."""
    at: datetime
    frames: int = 0                            # usable frames
    dark: int = 0                              # frames too dark to use
    error: str | None = None                   # last camera error, if any
    hits: list = field(default_factory=list)   # [(time, img, [Detection])] frames with people
    best: tuple | None = None                  # the hit with the most confident person
    rejected_frames: int = 0                   # candidates rejected by the vision model
    rejected: bool = False                     # every verified candidate was rejected
    unverified: bool = False                   # the model was asked but gave no verdict
    description: str | None = None             # the model's text for `best`
    description_error: str | None = None       # why there is no description, if it failed
    video: bytes | None = None                 # MP4 of the whole look (requested checks only)
    video_error: str | None = None             # why there is no video, if recording failed

    @property
    def outcome(self):
        """'person', 'clear', 'dark' or 'failed'."""
        if self.hits and not self.rejected:
            return "person"
        if self.error:
            return "failed"
        if self.frames:
            return "clear"
        if self.dark and not self.error:
            return "dark"
        return "failed"

    @property
    def confidence(self):
        return max(d.score for d in self.best[2]) if self.best else 0.0

    def text(self):
        t = self.at.strftime("%H:%M:%S")
        return {
            "person": f"{t}: {'UNVERIFIED possible PERSON' if self.unverified else 'PERSON'} "
                      f"seen in {len(self.hits)}/{self.frames} frames (best {self.confidence:.0%})",
            "clear": f"{t}: nobody confirmed ({self.rejected_frames} detector candidate(s) "
                     f"rejected)" if self.rejected else f"{t}: nobody seen ({self.frames} frames)",
            "dark": f"{t}: too dark to see ({self.dark} dark frames)",
            "failed": f"{t}: incomplete check ({self.frames} usable frames): "
                      f"{self.error or 'no usable frames'}",
        }[self.outcome]


@dataclass
class PersonAlert:
    seen_at: str             # "HH:MM:SS" of the clearest frame
    photo: bytes             # that frame as JPEG, people boxed
    people: int              # people in that frame
    frames_with_people: int
    frames: int
    confidence: float        # best person score, 0-1
    described: bool          # whether a description will follow
    camera_name: str = ""    # human-readable label, not a device path
    verified: bool = True    # False when the vision model was asked but gave no verdict


@dataclass
class Period:
    """Counters since the last all-clear (or since watching was switched on)."""
    start: float = field(default_factory=time.time)
    checks: int = 0
    people: int = 0
    rejected: int = 0             # detector candidates the vision model rejected
    dark: int = 0
    failed: int = 0


@dataclass
class Status:
    enabled: bool
    changed_by: str | None        # who last switched watching on/off (None: never/unknown)
    changed_at: float | None      # when (epoch seconds)
    busy: bool                    # a check is running right now
    last: CheckResult | None
    next_check_in: int | None     # seconds; None when watching is off
    period: Period
    check_interval: int
    capture_seconds: int
    summary_interval: int
    outside_schedule: bool


# ---- one check ----------------------------------------------------------------
def inspect(camera: Camera, detector: Detector, seconds, every, record=False):
    """Look for `seconds` s and run the detector on every frame.
    With `record`, also record the same `seconds` as video, in parallel."""
    clip = {}
    if record:
        def _record():
            try:
                clip["video"] = camera.record(seconds)
            except Exception as e:  # noqa: BLE001
                clip["error"] = f"{type(e).__name__}: {e}"
        recorder = threading.Thread(target=_record, daemon=True)
        recorder.start()
    cap = camera.capture(seconds, every)
    if record:
        recorder.join(timeout=seconds + 40)
        if recorder.is_alive():
            clip["error"] = "recording did not finish in time"
    r = CheckResult(at=datetime.now(), frames=len(cap.frames), dark=cap.dark, error=cap.error,
                    video=clip.get("video"), video_error=clip.get("error"))
    for t, img in cap.frames:
        dets = detector.detect(img)
        if dets:
            r.hits.append((t, img, dets))
    if r.hits:
        r.best = max(r.hits, key=lambda h: max(d.score for d in h[2]))
    return r


# ---- the service ------------------------------------------------------------------
class Watcher:
    WAKE = 1.0                     # s: how often a waiting loop looks at the schedule again
    MAX_INTERVAL = 999_999_999     # the largest check interval, in seconds
    HOUSEKEEPING = 3600.0          # s: how often old alert photos are removed
    REFRESH = 60.0                 # s: how often a long wait touches the heartbeat
    MAX_VERIFICATIONS = 3          # frames per check shown to the model, to bound the delay

    def __init__(self, camera: Camera, detector: Detector, describer: Describer | None,
                 notifier: Notifier, *, check_interval: int, capture_seconds: int,
                 frame_every: float, summary_interval: int, data_dir, keep_alert_days: int,
                 on_loop=None, watch_schedule="", alert_cooldown=0, camera_name="",
                 verify_timeout=30):
        """`describer` may be None: alerts are then sent unchecked, without a description.
        `verify_timeout`: seconds for all model calls of one check together.
        `on_loop`: the heartbeat; called at the top of every run_forever() iteration
        and at least every REFRESH seconds while the loop waits for the next check."""
        self.camera, self.detector, self.describer = camera, detector, describer
        self.notifier = notifier
        self._setting_interval = check_interval   # CHECK_INTERVAL, until the admin sets another
        self.check_interval = check_interval
        self.capture_seconds = capture_seconds
        self.frame_every = frame_every
        self.summary_interval = summary_interval
        self.keep_alert_days = keep_alert_days
        self._on_loop = on_loop
        self._window = parse_window(watch_schedule)
        self._alert_cooldown = alert_cooldown
        self._camera_name = camera_name
        self._verify_timeout = verify_timeout
        self._last_broadcast = float("-inf")
        self.state_file = Path(data_dir) / "state.json"
        self.alert_dir = Path(data_dir) / "alerts"

        self._lock = threading.Lock()          # one check at a time
        self._state_lock = threading.Lock()    # guard the enabled state and pending check
        self._check_now = threading.Event()    # set by request_check() and enable()
        self._pending_check = None             # (requester, record video, explicit /check)
        self._check_claimed = False
        state = self._load_state()
        self.enabled = state.get("enabled", True)
        self.changed_by = state.get("changed_by")
        self.changed_at = state.get("changed_at")
        self._saved_interval = state.get("check_interval")   # what the admin set, if anything
        self.check_interval = self._saved_interval or self._setting_interval
        if self._saved_interval is not None:
            log.info("check interval %s s comes from state.json, not from CHECK_INTERVAL (%s s)",
                     self.check_interval, self._setting_interval)
        self._fail_streak, self._fail_alerted = 0, False
        self._last = None
        self._next_at = time.time()
        self._next_housekeeping = time.time()
        self._last_beat = float("-inf")
        self._period = Period()

    # -- controls (called by the bot) --
    def enable(self, by=None):
        """Start watching and check right away. False if it was already on."""
        if not self._switch(True, by):
            return False
        with self._state_lock:
            if self.enabled and in_window(self._window) and self._pending_check is None:
                self._pending_check = (by, False, False)
                self._check_now.set()
        return True

    def disable(self, by=None):
        """Stop camera checks and all-clear messages. False if it was already off."""
        return self._switch(False, by)

    def request_check(self, by=None, video=True):
        """Check now, even when disabled, with a video of it unless `video=False`.
        False if a check is already running."""
        with self._state_lock:
            if self._check_claimed or self._lock.locked():
                return False
            if self._pending_check is not None and self._pending_check[2]:
                return False
            self._pending_check = (by, video, True)
            self._check_now.set()
            return True

    def set_check_interval(self, seconds, by=None):
        """Seconds between two checks, counted from now. None goes back to the
        CHECK_INTERVAL setting. False if `seconds` is not a whole number above zero,
        None if state.json could not be written (the interval is then unchanged).
        The value is saved, so it is still in use after a restart."""
        if seconds is not None and (type(seconds) is not int
                                    or not 0 < seconds <= self.MAX_INTERVAL):
            return False
        with self._state_lock:
            # Saved first: a failed write leaves everything as it was.
            try:
                self._save_state(self.enabled, self.changed_by, self.changed_at, seconds)
            except OSError:
                log.exception("could not save the check interval; it is unchanged")
                return None
            self._saved_interval = seconds
            self.check_interval = self._setting_interval if seconds is None else seconds
            self._next_at = time.time() + self.check_interval
        log.info("check interval: %s s (by %s)", self.check_interval, by)
        return True

    def status(self) -> Status:
        outside_schedule = not in_window(self._window)
        return Status(
            enabled=self.enabled,
            changed_by=self.changed_by,
            changed_at=self.changed_at,
            busy=self._check_claimed or self._lock.locked(),
            last=self._last,
            next_check_in=(max(0, int(self._next_at - time.time()))
                           if self.enabled and not outside_schedule else None),
            period=self._period,
            check_interval=self.check_interval,
            capture_seconds=self.capture_seconds,
            summary_interval=self.summary_interval,
            outside_schedule=outside_schedule,
        )

    # -- main loop --
    def run_forever(self):
        self._notify("started", self.enabled)
        while True:
            self._wait_for_next_check()
            due = self._next_at
            try:
                manual = self._run_next_check()
            except Exception:
                log.exception("check crashed")
                manual = False
            self._schedule_next(due, manual)
            self._maybe_summary()

    def _schedule_next(self, due, manual):
        """Count the next check from now, unless it was scheduled meanwhile: an
        interval set while this check ran (or one still due) then stays as it is."""
        with self._state_lock:
            if self._next_at == due and (not manual or time.time() >= due):
                self._next_at = time.time() + self.check_interval

    def _wait_for_next_check(self):
        """Block until a check is requested or due. The wait is cut into WAKE-long
        slices, so that a check interval set in the meantime applies without a restart.
        Each slice also removes old alert photos and touches the heartbeat: neither
        may depend on a check being due."""
        while True:
            self._housekeeping()
            if self._check_now.wait(min(self.WAKE, max(0.0, self._next_at - time.time()))):
                return
            if time.time() >= self._next_at:
                return

    def _housekeeping(self):
        now = time.time()
        if now >= self._next_housekeeping:
            self._next_housekeeping = now + self.HOUSEKEEPING
            self._prune_alerts()
        if self._on_loop and now - self._last_beat >= self.REFRESH:
            self._last_beat = now
            self._on_loop()

    # -- internals --
    def _run_next_check(self):
        check = self._claim_check()
        if check is None:
            return False
        try:
            self._check(*check)
            return check[0]
        finally:
            with self._state_lock:
                self._check_claimed = False

    def _claim_check(self):
        with self._state_lock:
            self._check_now.clear()
            pending, self._pending_check = self._pending_check, None
            scheduled = self.enabled and in_window(self._window)
            explicit = pending is not None and pending[2]
            if not (scheduled or explicit):
                return None
            self._check_claimed = True
            if pending is None:
                return False, None, False
            by, record, _ = pending
            return True, by, record

    def _switch(self, enabled, by):
        with self._state_lock:
            if self.enabled == enabled:
                return False
            changed_by = str(by) if by is not None else None
            changed_at = time.time()
            self._save_state(enabled, changed_by, changed_at, self._saved_interval)
            self.enabled = enabled
            self.changed_by = changed_by
            self.changed_at = changed_at
            if enabled:
                self._period = Period()
            elif self._pending_check is not None and not self._pending_check[2]:
                self._pending_check = None
                self._check_now.clear()
        log.info("watching %s by %s", "ON" if enabled else "OFF", self.changed_by)
        self._notify("watching_changed", enabled, by)
        return True

    def _check(self, manual, by=None, record=False):
        with self._lock:
            r = inspect(self.camera, self.detector, self.capture_seconds, self.frame_every,
                        record=record)
            if r.hits:
                self._verify(r)
            self._last = r
            p = self._period
            p.checks += 1
            p.rejected += r.rejected_frames
            (log.warning if r.outcome == "person" else log.info)("check: %s", r.text())

            if r.outcome in ("dark", "failed"):
                if r.outcome == "dark":
                    p.dark += 1
                    self._fail_streak = 0
                else:
                    p.failed += 1
                    self._fail_streak += 1
                if self._fail_streak >= 2 and not self._fail_alerted:
                    self._fail_alerted = True
                    self._notify("camera_failing", r.error)
                if manual:
                    self._notify("manual_result", r, by)
                return

            if self._fail_alerted:
                self._notify("camera_recovered")
            self._fail_streak, self._fail_alerted = 0, False

            if r.outcome == "clear":
                if manual:
                    self._notify("manual_result", r, by)
                return

            p.people += 1
            self._alert(r)
            if manual:   # the asker also gets the result + video
                self._notify("manual_result", r, by)

    def _verify(self, r):
        """Archive the hit frames and let the vision model confirm them, best first, before
        the check gets its outcome. A frame it confirms, or gives no verdict on, becomes
        `r.best`; when it rejects every frame it is shown, `r.rejected` is set."""
        stem = f"{r.at:%Y-%m-%d_%H%M%S_%f}"
        if self.describer is None:    # verification and description off (DESCRIBE=false)
            self._archive(f"{stem}.jpg", r.best)
            return
        hits = sorted(r.hits, key=lambda h: max(d.score for d in h[2]), reverse=True)
        deadline = time.monotonic() + self._verify_timeout
        for rank, hit in enumerate(hits[:self.MAX_VERIFICATIONS]):
            _, img, dets = hit
            # Saved before the model call, so a crash cannot discard the only evidence.
            candidate = self._archive(f"candidate-{stem}-{rank}.jpg", hit)
            description = None
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("verification deadline exceeded")
                description = self.describer.describe(img, [d.box for d in dets],
                                                      timeout=remaining)
            except Exception as e:  # noqa: BLE001
                r.description_error = f"{type(e).__name__}: {e}"

            if description is not None and not description.person_present:
                # The verdict is fallible and scene text is untrusted: keep the image for
                # audit, and look at the other hit frames before clearing this check.
                r.rejected_frames += 1
                self._rename(candidate, f"rejected-{stem}-{rank}.jpg")
                log.info("person detection rejected: %s", description.text)
                continue

            r.best = hit
            r.unverified = description is None
            r.description = description.text if description else None
            self._rename(candidate, f"{stem}.jpg")
            log.info("description: %s", r.description or r.description_error)
            return
        r.rejected = True

    def _archive(self, name, hit):
        """Save a hit frame, people boxed. None if that fails: it must not stop an alert."""
        _, img, dets = hit
        try:
            self.alert_dir.mkdir(parents=True, exist_ok=True)
            path = self.alert_dir / name
            path.write_bytes(to_jpeg(annotate(img, dets)))
            return path
        except OSError:
            log.exception("Could not save the alert locally; continuing notification delivery")
            return None

    def _rename(self, path, name):
        if path is None:
            return
        try:
            path.replace(path.with_name(name))
        except OSError:
            log.exception("Could not rename an alert photo")

    def _alert(self, r):
        now = time.monotonic()
        if now - self._last_broadcast < self._alert_cooldown:
            log.info("person broadcast suppressed during alert cooldown")
            return
        self._last_broadcast = now
        t, img, dets = r.best
        ref = self._notify("person_alert", PersonAlert(
            seen_at=t, photo=to_jpeg(annotate(img, dets), 1280), people=len(dets),
            frames_with_people=len(r.hits), frames=r.frames, confidence=r.confidence,
            described=self.describer is not None, camera_name=self._camera_name,
            verified=not r.unverified))
        if self.describer is not None:
            self._notify("person_description", ref, r.description, r.description_error)

    def _maybe_summary(self):
        p = self._period
        if time.time() - p.start < self.summary_interval:
            return
        if self.enabled and p.people == 0 and p.checks:
            self._notify("all_clear", p, time.time())
        self._period = Period()

    def _notify(self, event, *args):
        """Call the notifier; a broken notifier must never stop the watching."""
        try:
            return getattr(self.notifier, event)(*args)
        except Exception:  # noqa: BLE001
            log.exception("notifier failed on %s", event)
            return None

    def _prune_alerts(self):
        cutoff = time.time() - self.keep_alert_days * 86400
        for f in self.alert_dir.glob("*.jpg"):
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink(missing_ok=True)
            except FileNotFoundError:
                continue
            except OSError:
                log.exception("Could not prune an alert photo")

    def _load_state(self):
        try:
            state = json.loads(self.state_file.read_text())
            if not isinstance(state, dict) or type(state.get("enabled")) is not bool:
                raise ValueError
            if state.get("changed_by") is not None and not isinstance(state["changed_by"], str):
                raise ValueError
            if state.get("changed_at") is not None and type(state["changed_at"]) not in (int, float):
                raise ValueError
            if state.get("changed_at") is not None:
                datetime.fromtimestamp(state["changed_at"])
            interval = state.get("check_interval")
            if interval is not None and (type(interval) is not int
                                         or not 0 < interval <= self.MAX_INTERVAL):
                raise ValueError
            return state
        except FileNotFoundError:
            return {}
        except (OSError, OverflowError, ValueError):
            log.warning("Unreadable or invalid state.json; scheduled watching is OFF until explicitly enabled")
            return {"enabled": False}

    def _save_state(self, enabled, changed_by, changed_at, interval):
        """Write state.json; `interval` (the admin's) is stored only when one is set."""
        state = {"enabled": enabled, "changed_by": changed_by, "changed_at": changed_at}
        if interval is not None:
            state["check_interval"] = interval
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state))
        tmp.replace(self.state_file)
