"""Telegram side: turns core events into messages, and messages into core calls.

TelegramNotifier  - implements core.Notifier: sends every event to all members
TelegramBot       - long-polls Telegram; handles commands, join requests and the
                    admin's buttons (approve / deny / remove / unblock)

Roles (see members.py): the admin (TELEGRAM_CHAT_ID) and approved members can
use /on /off /check /status /help; only the admin can manage members (/members)
and set the check interval (/interval).
Strangers who write to the bot are offered to the admin as a join request.
Only private chats count: if the bot is added to a group, it ignores it.
"""
import logging
import re
import sqlite3
import threading
import time
from datetime import datetime

from housewatch.members import Person
from housewatch.notify.telegram.api import TelegramAuthError

log = logging.getLogger("house-watch")

MEMBER_COMMANDS = [("on", "Start watching"), ("off", "Stop watching"),
                   ("check", "Check the camera right now"), ("status", "Show the state"),
                   ("help", "List commands")]
ADMIN_COMMANDS = MEMBER_COMMANDS + [("members", "Manage who can use the bot"),
                                    ("interval", "Seconds between checks")]

INTERVAL_USAGE = "Usage: /interval <seconds> (a whole number above zero) or /interval default."


def _every(seconds):
    """How often something happens: '30 s', '5 min', 'hour'."""
    if seconds == 3600:
        return "hour"
    if seconds % 60:
        return f"{seconds} s"
    return f"{seconds // 60} min"


def _in(seconds):
    """How long until something happens: '40 s', '5 min'."""
    return f"{seconds} s" if seconds < 60 else f"{seconds // 60} min"


def _seconds(text):
    """A number of seconds as typed after /interval, or None if `text` is not one."""
    if not re.fullmatch(r"[0-9]{1,9}", text):   # Watcher.MAX_INTERVAL has nine digits
        return None
    return int(text) or None


def _hm(epoch=None):
    return datetime.fromtimestamp(epoch or time.time()).strftime("%H:%M")


class TelegramNotifier:
    """Sends core events to the admin and every member."""

    def __init__(self, api, members, *, outbox=None):
        self.api, self.members = api, members
        self.outbox = outbox

    def send(self, chat, text, reply_to=None, buttons=None):
        try:
            return self.api.send(chat, text, reply_to, buttons)
        except Exception as e:  # noqa: BLE001
            log.error("could not send telegram message to %s: %s", chat, e)
            return None

    def broadcast(self, text, exclude=()):
        for chat in self.members.recipients():
            if chat not in exclude:
                self.send(chat, text)

    # -- core.Notifier events --
    def started(self, enabled):
        self.broadcast(f"🏠 house-watch started. Watching is {'ON' if enabled else 'OFF'}. "
                       "Send /help for commands.")

    def watching_changed(self, enabled, by):
        icon, state = ("👁", "ON") if enabled else ("💤", "OFF")
        who = getattr(by, "chat_id", None)
        self.broadcast(f"{icon} {by or 'Someone'} turned watching {state} ({_hm()}).",
                       exclude=(who,))

    def person_alert(self, a):
        """Photo to everyone; uploaded once, then re-sent by Telegram file_id."""
        location = f" ({a.camera_name})" if a.camera_name else ""
        title = "Person detected" if a.verified else "Possible person detected (UNVERIFIED)"
        caption = (f"🚨 {title}{location} at {a.seen_at}\n"
                   f"{a.people} person(s) in the clearest frame; seen in "
                   f"{a.frames_with_people} of {a.frames} frames (confidence {a.confidence:.0%}).")
        if a.described and self.outbox is None:
            caption += "\nDescription follows…"
        refs, photo = {}, a.photo
        for chat in self.members.recipients():
            if self.outbox is not None:
                try:
                    if self.outbox.enqueue(chat, a.photo, caption):
                        continue
                except sqlite3.Error:
                    log.warning("Could not write to the Telegram photo outbox")
                log.warning("Telegram photo not queued; sending a text fallback")
                sent = self.send(chat, caption)
                refs[chat] = sent["message_id"] if sent else None
                continue
            try:
                msg = self.api.photo(chat, photo, caption)
                refs[chat] = msg["message_id"]
                if isinstance(photo, bytes) and msg.get("photo"):
                    photo = msg["photo"][-1]["file_id"]   # largest size, reuse for the rest
            except Exception as e:  # noqa: BLE001
                log.error("could not send alert photo to %s: %s", chat, e)
                sent = self.send(chat, caption)
                refs[chat] = sent["message_id"] if sent else None
        return refs

    def person_description(self, refs, text, error):
        msg = f"🧠 {text}" if text else f"🧠 (no description: the local model failed: {error})"
        for chat in self.members.recipients():
            self.send(chat, msg, reply_to=(refs or {}).get(chat))

    def all_clear(self, p, end):
        window = f"{_hm(p.start)}–{_hm(end)}"
        if p.dark or p.failed:
            usable = p.checks - p.dark - p.failed
            lines = [f"⚠️ Incomplete monitoring {window}: "
                     f"{usable} of {p.checks} checks completed with usable coverage."]
        else:
            seen = "confirmed" if p.rejected else "detected"
            lines = [f"🟢 No person {seen} during {p.checks} checks ({window})."]
        if p.rejected:
            lines.append(f"🔎 {p.rejected} detector candidate(s) rejected; images kept locally.")
        if p.dark:
            lines.append(f"🌙 {p.dark} check(s) were too dark to see anything.")
        if p.failed:
            lines.append(f"⚠️ {p.failed} check(s) failed or had missing frames.")
        self.broadcast("\n".join(lines))

    def camera_failing(self, error):
        self.broadcast(f"⚠️ Camera checks are failing: {error}\n"
                       "I'll tell you when they work again.")

    def camera_recovered(self):
        self.broadcast("✅ Camera checks are working again.")

    def manual_result(self, r, by):
        """Result + video, only to whoever asked (a person found also went to everyone)."""
        chat = getattr(by, "chat_id", None) or self.members.admin_id
        text = (f"🔎 Check: {r.text()}" if r.outcome == "clear" and r.rejected
                else f"✅ Check: nobody seen ({r.frames} frames)." if r.outcome == "clear"
                else f"🚨 Check: {r.text()}" if r.outcome == "person"
                else f"Check: {r.text()}")
        if r.video:
            caption = f"{text}\n🎥 Video of the whole check."
            try:
                self.api.video(chat, r.video, caption)
                return
            except Exception as e:  # noqa: BLE001
                log.warning("sendVideo failed (%s), sending the clip as a file", e)
            try:
                self.api.document(chat, r.video, f"check-{r.at:%Y%m%d-%H%M%S}.mp4",
                                  "video/mp4", caption)
                return
            except Exception as e:  # noqa: BLE001
                log.error("could not send the check video: %s", e)
                text += "\n(The video could not be sent.)"
        elif r.video_error:
            text += f"\n(No video: {r.video_error})"
        self.send(chat, text)


class TelegramBot:
    def __init__(self, api, members=None, watcher=None, notifier=None, on_poll=None,
                 on_auth_error=None):
        """members=None means setup mode: only tell people their chat id.
        `on_poll` is called before every poll, `on_auth_error` once when Telegram
        starts rejecting the token (both for the heartbeat)."""
        self.api, self.members, self.watcher, self.notifier = api, members, watcher, notifier
        self._on_poll, self._on_auth_error = on_poll, on_auth_error

    def setup_menu(self):
        """The "/" command menu: member commands for all, plus /members for the admin."""
        try:
            self.api.set_commands(MEMBER_COMMANDS)
            self.api.set_commands(ADMIN_COMMANDS, chat=self.members.admin_id)
        except Exception as e:  # noqa: BLE001
            log.warning("could not set the command menu: %s", e)

    def poll_forever(self):
        offset = None
        while True:
            if self._on_poll:
                self._on_poll()
            try:
                for u in self.api.updates(offset):
                    offset = u["update_id"] + 1
                    try:
                        self.handle_update(u)
                    except Exception:  # noqa: BLE001
                        log.exception("update failed")
            except TelegramAuthError as e:
                # The token worked so far and is rejected now (revoked, or the bot was
                # deleted). Nothing can be sent or received until .env is fixed; say it
                # once, then stop. The watcher keeps looking and saving photos.
                log.error("Telegram rejected the bot token (%s). Put a new one in .env and "
                          "run: docker compose up -d", e)
                if self._on_auth_error:
                    self._on_auth_error()
                threading.Event().wait()
            except Exception as e:  # noqa: BLE001
                log.warning("telegram poll failed: %s", e)
                time.sleep(10)

    def handle_update(self, u):
        if "message" in u:
            self.handle_message(u["message"])
        elif "callback_query" in u:
            self.handle_button(u["callback_query"])

    def _reply(self, chat, text, buttons=None):
        try:
            return self.api.send(chat, text, buttons=buttons)
        except Exception as e:  # noqa: BLE001
            log.error("could not send telegram message to %s: %s", chat, e)
            return None

    # -- messages --
    def handle_message(self, msg):
        chat = msg.get("chat", {})
        if chat.get("type") != "private":
            return                                  # groups/channels are ignored
        chat_id = str(chat.get("id", ""))
        if self.members is None:                    # setup mode
            log.warning("setup: message from chat id %s", chat_id)
            self._reply(chat_id, f"Setup mode. Your chat id is {chat_id}.\n"
                                 "Put TELEGRAM_CHAT_ID=<that number> in the .env file of the "
                                 "project and restart the service (docker compose up -d).")
            return

        person = Person.from_message(msg)
        role = self.members.role(chat_id)
        if role in ("admin", "member"):
            words = (msg.get("text") or "").split()
            cmd = words[0].split("@")[0].lower() if words else ""
            self.command(person, role, cmd, words[1:])
        elif role == "pending":
            self._reply(chat_id, "⏳ Your request is still waiting for the admin's approval.")
        elif role == "blocked":
            log.info("ignored message from blocked chat %s", chat_id)
        else:
            self.join_request(person)

    def command(self, person, role, cmd, args=()):
        w, chat = self.watcher, person.chat_id
        if cmd == "/on":
            if w.enable(by=person):
                s = w.status()
                follow_up = ("Outside the monitoring window." if s.outside_schedule
                             else "Checking now…")
                self._reply(chat, f"👁 Watching ON: checking every {_every(s.check_interval)}, "
                                  f"all-clear every {_every(s.summary_interval)}. "
                                  f"Everyone has been told. {follow_up}")
            else:
                self._reply(chat, f"Watching is already ON{self._since()}.")
        elif cmd == "/off":
            if w.disable(by=person):
                self._reply(chat, "💤 Watching OFF: no new automatic camera checks. "
                                  "A check already started can finish, and /check still works. "
                                  "Everyone has been told.")
            else:
                self._reply(chat, f"Watching is already OFF{self._since()}.")
        elif cmd == "/check":
            if w.request_check(by=person):
                self._reply(chat, f"Checking now ({w.status().capture_seconds} s); "
                                  "the result and a video follow…")
            else:
                self._reply(chat, "Already checking, the result follows.")
        elif cmd == "/status":
            self._reply(chat, self._status_text(role))
        elif cmd == "/members" and role == "admin":
            self.show_members()
        elif cmd == "/interval" and role == "admin":
            self.set_interval(person, args)
        else:
            extra = ("\n/members – manage who can use the bot\n/interval – seconds between checks"
                     if role == "admin" else "")
            self._reply(chat, "Commands:\n/on – start watching\n/off – stop watching\n"
                              "/check – check right now\n/status – show state" + extra)

    def set_interval(self, person, args):
        """/interval shows the seconds between checks, /interval <seconds> changes
        them and /interval default returns to the CHECK_INTERVAL setting."""
        chat, w = person.chat_id, self.watcher
        if not args:
            self._reply(chat, f"⏱ Checks run every {_every(w.check_interval)}. Change it with "
                              "/interval <seconds> (for example /interval 30) or /interval default.")
            return
        word = args[0].lower()
        seconds = None if word == "default" else _seconds(word)
        before = w.check_interval
        result = False if len(args) > 1 or (seconds is None and word != "default") \
            else w.set_check_interval(seconds, by=person)
        if result is False:
            self._reply(chat, INTERVAL_USAGE)
        elif result is None:
            self._reply(chat, "⚠️ Could not save that: the data folder is not writable. "
                              f"Checks still run every {_every(w.check_interval)}.")
        elif seconds is None:
            self._reply(chat, f"⏱ Checks run every {_every(w.check_interval)} again, "
                              "the CHECK_INTERVAL setting.")
        else:
            self._reply(chat, f"⏱ Checks run every {_every(w.check_interval)} now "
                              f"(before: {_every(before)}). This is kept after a restart.")

    def _since(self):
        s = self.watcher.status()
        if not s.changed_at:
            return ""
        return f" (since {_hm(s.changed_at)}" + (f", by {s.changed_by})" if s.changed_by else ")")

    def _status_text(self, role):
        s = self.watcher.status()
        nxt = ("outside the monitoring window" if s.enabled and s.outside_schedule
               else f"next check in {_in(s.next_check_in)}" if s.enabled
               else "no checks scheduled")
        p = s.period
        lines = [f"Watching: {'ON' if s.enabled else 'OFF'}{self._since()}, {nxt}",
                 f"Last check: {s.last.text() if s.last else 'no check yet'}",
                 f"This period: {p.checks} checks, {p.people} with a person, "
                 f"{p.rejected} rejected candidate(s), {p.dark} dark, {p.failed} failed."]
        if role == "admin":
            lines.append(f"Members: {len(self.members.list('members'))}, "
                          f"waiting: {len(self.members.list('pending'))}")
            if self.notifier.outbox is not None:
                lines.append(f"Pending alert photos: {self.notifier.outbox.count()}")
        return "\n".join(lines)

    # -- joining --
    def join_request(self, person):
        if not self.members.request(person):
            log.warning("join request from %s refused: too many pending", person.chat_id)
            self._reply(person.chat_id, "Sorry, too many requests are waiting. Try again later.")
            return
        log.info("join request from %s (%s)", person.label, person.chat_id)
        self._reply(person.chat_id, "🙋 This is a private home-security bot. "
                                    "Your request to join has been sent to the admin.")
        self._reply(self.members.admin_id,
                    f"🙋 {person.label} wants to use house-watch.\n"
                    "Approved members get every alert and can switch watching on/off.",
                    buttons=[[("✅ Approve", f"approve:{person.chat_id}"),
                              ("🚫 Deny", f"deny:{person.chat_id}")]])

    def show_members(self):
        admin = self.members.admin_id
        members = self.members.list("members")
        pending = self.members.list("pending")
        blocked = self.members.list("blocked")
        if not (members or pending or blocked):
            self._reply(admin, "No members yet. Housemates can join by opening this bot "
                               "and pressing Start; you'll get Approve / Deny buttons.")
            return
        for p in members:
            self._reply(admin, f"👤 {p.label}, member since {p.since[:10]}",
                        buttons=[[("Remove", f"remove:{p.chat_id}")]])
        for p in pending:
            self._reply(admin, f"⏳ {p.label} asked to join on {p.since[:10]}",
                        buttons=[[("✅ Approve", f"approve:{p.chat_id}"),
                                  ("🚫 Deny", f"deny:{p.chat_id}")]])
        for p in blocked:
            self._reply(admin, f"🚫 {p.label}, denied on {p.since[:10]}",
                        buttons=[[("Unblock (may ask again)", f"unblock:{p.chat_id}")]])

    # -- admin buttons --
    def handle_button(self, cq):
        cb_id = cq.get("id")
        if str(cq.get("from", {}).get("id")) != self.members.admin_id:
            self.api.answer_button(cb_id, "Only the admin can do this.")
            return
        action, _, target = (cq.get("data") or "").partition(":")
        handler = {"approve": self._approve, "deny": self._deny,
                   "remove": self._remove, "unblock": self._unblock}.get(action)
        result = handler(target) if handler else None
        self.api.answer_button(cb_id, None if result else "Already handled.")
        msg = cq.get("message") or {}
        if result and msg:   # replace the buttons with what was done
            try:
                self.api.edit(msg["chat"]["id"], msg["message_id"], result)
            except Exception as e:  # noqa: BLE001
                log.warning("could not edit admin message: %s", e)

    def _approve(self, chat_id):
        p = self.members.approve(chat_id)
        if not p:
            return None
        log.info("approved %s (%s)", p.label, p.chat_id)
        s = self.watcher.status()
        self._reply(p.chat_id, f"✅ Welcome to house-watch, {p.name}! You'll get alerts and "
                               "all-clears. Watching is currently "
                               f"{'ON' if s.enabled else 'OFF'}.\nSend /help for commands.")
        self.notifier.broadcast(f"👋 {p.name} joined house-watch.",
                                exclude=(p.chat_id, self.members.admin_id))
        return f"✅ {p.label} approved."

    def _deny(self, chat_id):
        p = self.members.deny(chat_id)
        if not p:
            return None
        log.info("denied %s (%s)", p.label, p.chat_id)
        self._reply(p.chat_id, "Your request to join was declined.")
        return f"🚫 {p.label} denied. Further messages from them are ignored."

    def _remove(self, chat_id):
        p = self.members.remove(chat_id)
        if not p:
            return None
        log.info("removed %s (%s)", p.label, p.chat_id)
        self._reply(p.chat_id, "You were removed from house-watch and will get no more messages.")
        self.notifier.broadcast(f"👋 {p.name} was removed from house-watch.",
                                exclude=(self.members.admin_id,))
        return f"Removed {p.label}."

    def _unblock(self, chat_id):
        p = self.members.unblock(chat_id)
        return f"{p.label} unblocked; they can ask to join again." if p else None
