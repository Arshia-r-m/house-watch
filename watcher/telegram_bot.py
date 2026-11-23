"""Telegram side: turns core events into messages, and commands into core calls.

TelegramNotifier  - implements core.Notifier (what the watcher reports)
TelegramBot       - long-polls for messages and handles /on /off /check /status /help
Only messages from TELEGRAM_CHAT_ID are obeyed. Without a chat id the bot is in
setup mode and just tells whoever writes to it their chat id.
"""
import logging
import time
from datetime import datetime

log = logging.getLogger("house-watch")


def _every(seconds):
    return "hour" if seconds == 3600 else f"{seconds // 60} min"


class TelegramNotifier:
    def __init__(self, api, chat_id):
        self.api, self.chat = api, chat_id

    def _send(self, text, reply_to=None):
        try:
            return self.api.send(self.chat, text, reply_to)
        except Exception as e:  # noqa: BLE001
            log.error("could not send telegram message: %s", e)

    def started(self, enabled):
        self._send(f"🏠 house-watch started. Watching is {'ON' if enabled else 'OFF'}. "
                   "Send /help for commands.")

    def person_alert(self, a):
        caption = (f"🚨 Person detected at {a.seen_at}\n"
                   f"{a.people} person(s) in the clearest frame; seen in "
                   f"{a.frames_with_people} of {a.frames} frames (confidence {a.confidence:.0%}).\n"
                   "Description follows…")
        try:
            return self.api.photo(self.chat, a.photo, caption)["message_id"]
        except Exception as e:  # noqa: BLE001
            log.error("could not send alert photo: %s", e)
            self._send(caption)
            return None

    def person_description(self, ref, text, error):
        self._send(f"🧠 {text}" if text else
                   f"🧠 (no description: the local model failed: {error})", reply_to=ref)

    def all_clear(self, p, end):
        since, until = (datetime.fromtimestamp(x).strftime("%H:%M") for x in (p.start, end))
        lines = [f"🟢 All clear {since}–{until}: {p.checks} checks, nobody seen."]
        if p.dark:
            lines.append(f"🌙 {p.dark} check(s) were too dark to see anything.")
        if p.failed:
            lines.append(f"⚠️ {p.failed} check(s) failed (camera unreachable).")
        self._send("\n".join(lines))

    def camera_failing(self, error):
        self._send(f"⚠️ Camera checks are failing: {error}\nI'll tell you when they work again.")

    def camera_recovered(self):
        self._send("✅ Camera checks are working again.")

    def manual_result(self, r):
        if r.outcome == "clear":
            self._send(f"✅ Manual check: nobody seen ({r.frames} frames).")
        else:
            self._send(f"Manual check: {r.text()}")


class TelegramBot:
    def __init__(self, api, chat_id, watcher=None):
        self.api, self.chat, self.watcher = api, chat_id, watcher

    def _reply(self, chat, text):
        try:
            self.api.send(chat, text)
        except Exception as e:  # noqa: BLE001
            log.error("could not send telegram message: %s", e)

    def poll_forever(self):
        offset = None
        while True:
            try:
                for u in self.api.updates(offset):
                    offset = u["update_id"] + 1
                    if "message" in u:
                        try:
                            self.handle(u["message"])
                        except Exception:  # noqa: BLE001
                            log.exception("command failed")
            except Exception as e:  # noqa: BLE001
                log.warning("telegram poll failed: %s", e)
                time.sleep(10)

    def handle(self, msg):
        chat = str(msg.get("chat", {}).get("id", ""))
        words = (msg.get("text") or "").split()
        cmd = words[0].split("@")[0].lower() if words else ""

        if not self.chat:
            log.warning("setup: message from chat id %s", chat)
            self._reply(chat, f"Setup mode. Your chat id is {chat}.\n"
                              "Put TELEGRAM_CHAT_ID=<that number> in "
                              "~/Services/house-watch/.env and restart the service.")
            return
        if chat != self.chat:
            log.warning("ignored message from unknown chat %s", chat)
            return

        w = self.watcher
        if cmd == "/on":
            w.enable()
            s = w.status()
            self._reply(chat, f"👁 Watching ON: checking every {_every(s.check_interval)}, "
                              f"all-clear every {_every(s.summary_interval)}. Checking now…")
        elif cmd == "/off":
            w.disable()
            self._reply(chat, "💤 Watching OFF: no camera checks and no messages until /on.")
        elif cmd == "/check":
            if w.request_check():
                self._reply(chat, f"Checking now ({w.status().capture_seconds} s)…")
            else:
                self._reply(chat, "Already checking, the result follows.")
        elif cmd == "/status":
            s = w.status()
            nxt = (f"next check in {s.next_check_in // 60} min" if s.enabled
                   else "no checks scheduled")
            p = s.period
            self._reply(chat, f"Watching: {'ON' if s.enabled else 'OFF'} ({nxt})\n"
                              f"Last check: {s.last.text() if s.last else 'no check yet'}\n"
                              f"This period: {p.checks} checks, {p.people} with a person, "
                              f"{p.dark} dark, {p.failed} failed.")
        else:
            self._reply(chat, "Commands:\n/on – start watching\n/off – stop watching\n"
                              "/check – check right now\n/status – show state")
