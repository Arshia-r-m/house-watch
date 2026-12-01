"""Tells Docker that the watcher is alive and working.

The service touches a file on every loop (watcher checks, Telegram polling).
The Compose healthcheck runs this file: exit 0 while the file is fresh, 1 when
it is missing (the watcher is waiting for a bot token, or Telegram rejected
it) or too old (a loop has stopped). `restart: unless-stopped` only sees a dead
process; this also sees a process that is up but doing nothing.
"""
import os
import sys
import time
from pathlib import Path

HEARTBEAT = Path(os.environ.get("HEARTBEAT_FILE", "/tmp/heartbeat"))


class Heartbeat:
    def __init__(self, path=HEARTBEAT):
        self.path = path
        self.failed = False

    def touch(self):
        """Called on every loop. Never raises: a heartbeat is only a courtesy."""
        if self.failed:
            return  # fail() was called: stay unhealthy until the process restarts
        try:
            self.path.touch()
        except OSError:
            pass  # nowhere to write (tests, a bare `python main.py`): nothing to tell

    def fail(self):
        """The service is up but cannot do its job. Removes the file and stops touching it."""
        self.failed = True
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass

    def check(self, max_age, now=None):
        """0 while healthy, else 1."""
        try:
            age = (time.time() if now is None else now) - self.path.stat().st_mtime
        except OSError:
            return 1
        return 0 if age < max_age else 1


def max_age():
    """How long a healthy watcher may go without touching the file: one wait for
    the next check, one capture, and the Telegram and model calls of one alert."""
    interval = int(os.environ.get("CHECK_INTERVAL", "300"))
    capture = int(os.environ.get("CAPTURE_SECONDS", "20"))
    return interval + capture + 900


if __name__ == "__main__":
    sys.exit(Heartbeat().check(max_age()))
