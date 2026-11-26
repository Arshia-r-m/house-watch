"""Tells Docker that the watcher is alive and working.

The service touches a file on every loop (watcher checks, Telegram polling).
The Compose healthcheck runs this file: exit 0 while the file is fresh, 1 when
it is missing (the watcher is waiting for a bot token) or too old (a loop has
stopped). `restart: unless-stopped` only sees a dead process; this also sees
a process that is up but doing nothing.
"""
import os
import sys
import time
from pathlib import Path

HEARTBEAT = Path(os.environ.get("HEARTBEAT_FILE", "/tmp/heartbeat"))


def touch():
    """Called on every loop. Never raises: a heartbeat is only a courtesy."""
    try:
        HEARTBEAT.touch()
    except OSError:
        pass  # nowhere to write (tests, a bare `python main.py`): nothing to tell


def check(max_age, now=None):
    """0 while the heartbeat is younger than `max_age` seconds, else 1."""
    try:
        age = (time.time() if now is None else now) - HEARTBEAT.stat().st_mtime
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
    sys.exit(check(max_age()))
