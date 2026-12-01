"""Optional, bounded persistent delivery of Telegram alert photos."""
import logging
import os
import sqlite3
import threading
import time
from contextlib import closing, contextmanager

from housewatch.notify.telegram.api import TelegramError

log = logging.getLogger("house-watch")


class PhotoOutbox:
    MAX_JOBS = 100
    MAX_PHOTO_BYTES = 1_048_576
    KEEP_SECONDS = 3600

    def __init__(self, path, api, members, clock=time.time):
        self.path, self.api, self.members, self.clock = path, api, members, clock
        self.wake = threading.Event()
        self.rate_limited_until = 0
        fd = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT NOT NULL, photo BLOB NOT NULL,
                caption TEXT NOT NULL, due REAL NOT NULL, expires REAL NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0
            )""")

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA secure_delete=ON")
            yield db

    def enqueue(self, chat, photo, caption):
        if len(photo) > self.MAX_PHOTO_BYTES:
            return False
        now = self.clock()
        with self._db() as db:
            db.execute("DELETE FROM jobs WHERE expires <= ?", (now,))
            if db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] >= self.MAX_JOBS:
                return False
            db.execute("INSERT INTO jobs(chat,photo,caption,due,expires) VALUES(?,?,?,?,?)",
                       (chat, photo, caption, now, now + self.KEEP_SECONDS))
        self.wake.set()
        return True

    def count(self):
        with self._db() as db:
            return db.execute("SELECT COUNT(*) FROM jobs WHERE expires > ?",
                              (self.clock(),)).fetchone()[0]

    def deliver_one(self):
        """Process one due job. More than one worker must not use the same database."""
        now = self.clock()
        with self._db() as db:
            db.execute("DELETE FROM jobs WHERE expires <= ?", (now,))
            if now < self.rate_limited_until:
                return False
            row = db.execute("SELECT id,chat,photo,caption,attempts FROM jobs "
                             "WHERE due <= ? ORDER BY due,id LIMIT 1", (now,)).fetchone()
        if row is None:
            return False
        job, chat, photo, caption, attempts = row
        delay = None
        if chat in self.members.recipients():
            try:
                self.api.photo(chat, photo, caption)
            except TelegramError as error:
                if error.code in (None, 429) or error.code >= 500:
                    wait = error.retry_after if type(error.retry_after) is int else 0
                    delay = max(wait, min(300, 5 * 2 ** min(attempts, 6)))
                    if error.code == 429:
                        self.rate_limited_until = self.clock() + delay
                else:
                    log.warning("Queued Telegram photo rejected (HTTP %s)", error.code)
        with self._db() as db:
            if delay is None:
                db.execute("DELETE FROM jobs WHERE id = ?", (job,))
            else:
                db.execute("UPDATE jobs SET due = ?, attempts = attempts + 1 WHERE id = ?",
                           (self.clock() + delay, job))
        return True

    def run(self):
        while True:
            try:
                if self.deliver_one():
                    continue
            except Exception:
                log.error("Could not process Telegram photo outbox; check storage and Telegram logs")
            self.wake.wait(2)
            self.wake.clear()
