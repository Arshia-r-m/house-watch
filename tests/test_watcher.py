"""Tests for core + Telegram bot logic, with fake camera/detector/model/Telegram.

No camera, model files or network needed. With Docker, from the repository root:
  docker build -t house-watch-watcher . && docker run --rm --network none \
    -v ./tests:/tests:ro house-watch-watcher python -m unittest discover -s /tests
Without Docker: pip install numpy pillow, then python -m unittest discover -s tests
"""
import json
import logging
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from PIL import Image

from housewatch.camera import Capture
from housewatch.core import CheckResult, Period, Watcher
from housewatch.detect import Detection
from housewatch.members import MembershipError, MemberStore
from housewatch.notify.telegram import TelegramAuthError
from housewatch.notify.telegram import TelegramBot, TelegramNotifier

ADMIN, SARA, BOB, EVE = "1", "2", "3", "666"
EMPTY = Image.new("RGB", (64, 48), (128, 128, 128))
PERSON = Image.new("RGB", (64, 48), (200, 100, 100))


def silence_logs():
    """These tests provoke errors on purpose; keep them out of the test output.
    A test that wants to read log lines calls logging.disable(logging.NOTSET)."""
    logging.disable(logging.CRITICAL)


class FakeCamera:
    mode = "empty"
    record_fail = False
    recorded = 0

    def record(self, seconds):
        self.recorded += 1
        if self.record_fail:
            raise TimeoutError("go2rtc slow")
        return b"MP4DATA"

    def capture(self, seconds, every):
        t = datetime.now().strftime("%H:%M:%S")
        return {"empty": Capture(frames=[(t, EMPTY)] * 3),
                "person": Capture(frames=[(t, EMPTY), (t, PERSON), (t, EMPTY)]),
                "dark": Capture(dark=5),
                "fail": Capture(error="URLError: refused")}[self.mode]


class FakeDetector:
    def detect(self, img):
        return [Detection(0.9, (1, 1, 20, 40))] if img is PERSON else []


class FakeDescriber:
    fail = False

    def describe(self, img):
        if self.fail:
            raise TimeoutError("slow")
        return "One person by the door."


class FakeAPI:
    """Records what would be sent to Telegram."""

    def __init__(self):
        self.out, self.n, self.uploads = [], 0, 0

    def _id(self):
        self.n += 1
        return self.n

    def send(self, chat, text, reply_to=None, buttons=None):
        self.out.append({"kind": "msg", "chat": str(chat), "text": text,
                         "reply_to": reply_to, "buttons": buttons})
        return {"message_id": self._id()}

    def photo(self, chat, photo, caption):
        if isinstance(photo, bytes):
            self.uploads += 1
        self.out.append({"kind": "photo", "chat": str(chat), "text": caption})
        return {"message_id": self._id(), "photo": [{"file_id": "small"}, {"file_id": "FILE"}]}

    video_fail = False

    def video(self, chat, mp4, caption):
        if self.video_fail:
            raise RuntimeError("telegram sendVideo: HTTP 400 wrong file")
        self.out.append({"kind": "video", "chat": str(chat), "text": caption, "size": len(mp4)})
        return {"message_id": self._id()}

    def document(self, chat, data, filename, mime, caption):
        self.out.append({"kind": "document", "chat": str(chat), "text": caption,
                         "filename": filename})
        return {"message_id": self._id()}

    def edit(self, chat, message_id, text):
        self.out.append({"kind": "edit", "chat": str(chat), "text": text})

    def answer_button(self, cb_id, text=None):
        self.out.append({"kind": "answer", "text": text})

    def set_commands(self, commands, chat=None):
        pass

    def take(self):
        out, self.out = self.out, []
        return out


def msg(chat, text, name="Sara", chat_type="private"):
    return {"chat": {"id": int(chat), "type": chat_type},
            "from": {"id": int(chat), "first_name": name}, "text": text}


class Base(unittest.TestCase):
    def setUp(self):
        silence_logs()
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.api = FakeAPI()
        self.cam, self.desc = FakeCamera(), FakeDescriber()
        self.members = MemberStore(self.data / "members.json", ADMIN)
        self.notifier = TelegramNotifier(self.api, self.members)
        self.w = self.make_watcher()
        self.bot = TelegramBot(self.api, self.members, self.w, self.notifier)

    def tearDown(self):
        logging.disable(logging.NOTSET)
        self.tmp.cleanup()

    def make_watcher(self, notifier=None, **options):
        return Watcher(self.cam, FakeDetector(), self.desc, notifier or self.notifier,
                       check_interval=300, capture_seconds=0, frame_every=0,
                       summary_interval=3600, data_dir=self.data, keep_alert_days=30, **options)

    def say(self, chat, text, name="Sara"):
        self.bot.handle_message(msg(chat, text, name))
        return self.api.take()

    def tap(self, chat, data):
        self.bot.handle_button({"id": "cb", "from": {"id": int(chat)}, "data": data,
                                "message": {"chat": {"id": int(chat)}, "message_id": 99}})
        return self.api.take()

    def join(self, chat, name):
        self.say(chat, "/start", name)
        self.tap(ADMIN, f"approve:{chat}")

    def run_requested_check(self):
        """What Watcher.run_forever does after /check or /on set the event."""
        self.assertTrue(self.w._run_next_check())
        return self.api.take()

    def to(self, out, chat):
        return [m for m in out if m.get("chat") == chat]


class CoreTests(Base):
    def test_archive_failure_does_not_suppress_person_alert(self):
        self.cam.mode = "person"
        self.w.alert_dir.write_text("not a directory")
        self.w._check(False)
        self.assertEqual(self.api.take()[0]["kind"], "photo")

    def test_named_camera_appears_in_shared_alert(self):
        self.cam.mode = "person"
        self.make_watcher(camera_name="Front door")._check(False)
        self.assertIn("(Front door)", self.api.take()[0]["text"])

    def test_cooldown_suppresses_broadcast_not_manual_result_or_archive(self):
        self.cam.mode = "person"
        watcher = self.make_watcher(alert_cooldown=600)
        watcher._check(False)
        self.assertEqual(self.api.take()[0]["kind"], "photo")
        watcher._check(True)
        out = self.api.take()
        self.assertEqual([message["kind"] for message in out], ["msg"])
        self.assertIn("PERSON", out[0]["text"])
        self.assertEqual(len(list((self.data / "alerts").glob("*.jpg"))), 2)
    def test_corrupt_state_does_not_turn_the_camera_on(self):
        for payload in ("[]", "{bad", '{"enabled": "false"}'):
            with self.subTest(payload=payload):
                path = self.data / "state.json"
                path.write_text(payload)
                self.assertFalse(self.make_watcher().enabled)
                self.assertEqual(path.read_text(), payload)

    def test_scheduled_check_nobody_is_silent(self):
        self.w._check(manual=False)
        self.assertEqual(self.api.take(), [])

    def test_person_alert_then_description_as_reply(self):
        self.cam.mode = "person"
        self.w._check(manual=False)
        out = self.api.take()
        self.assertEqual(out[0]["kind"], "photo")
        self.assertIn("seen in 1 of 3 frames", out[0]["text"])
        self.assertEqual(out[1]["reply_to"], 1)
        self.assertIn("One person by the door", out[1]["text"])
        self.assertEqual(len(list((self.data / "alerts").glob("*.jpg"))), 1)

    def test_alert_without_a_describer_sends_the_photo_only(self):
        """DESCRIBE=false: no description is asked for and the caption promises none."""
        self.cam.mode = "person"
        w = Watcher(self.cam, FakeDetector(), None, self.notifier,
                    check_interval=300, capture_seconds=0, frame_every=0,
                    summary_interval=3600, data_dir=self.data, keep_alert_days=30)
        w._check(False)
        out = self.api.take()
        self.assertEqual([m["kind"] for m in out], ["photo"])
        self.assertNotIn("Description follows", out[0]["text"])
        self.assertIn("PERSON", w.status().last.text())

    def test_model_failure_still_alerts(self):
        self.cam.mode, self.desc.fail = "person", True
        self.w._check(manual=False)
        out = self.api.take()
        self.assertEqual(out[0]["kind"], "photo")
        self.assertIn("model failed: TimeoutError", out[1]["text"])

    def test_camera_failing_warns_once_then_recovers(self):
        self.cam.mode = "fail"
        self.w._check(False)
        self.assertEqual(self.api.take(), [])
        self.w._check(False)
        self.assertIn("failing", self.api.take()[0]["text"])
        self.w._check(False)
        self.assertEqual(self.api.take(), [])
        self.cam.mode = "empty"
        self.w._check(False)
        self.assertIn("working again", self.api.take()[0]["text"])

    def test_all_clear_only_when_nobody_seen_and_on(self):
        self.w._check(False)
        self.w._check(False)
        self.w._period.start -= 3601
        self.w._maybe_summary()
        out = self.api.take()
        self.assertIn("No person detected", out[0]["text"])
        self.assertIn("2 checks", out[0]["text"])
        self.cam.mode = "person"
        self.w._check(False)
        self.api.take()
        self.w._period.start -= 3601
        self.w._maybe_summary()
        self.assertEqual(self.api.take(), [], "no all-clear in an hour with a person")

    def test_incomplete_period_does_not_report_clear(self):
        self.cam.mode = "dark"
        self.w._check(False)
        self.cam.mode = "fail"
        self.w._check(False)
        self.w._period.start -= 3601
        self.w._maybe_summary()
        text = self.api.take()[0]["text"]
        self.assertIn("Incomplete monitoring", text)
        self.assertIn("0 of 2", text)
        self.assertNotIn("nobody seen", text)

    def test_partial_capture_with_no_hits_is_not_clear(self):
        result = CheckResult(at=datetime.now(), frames=1, error="timeout")
        self.assertEqual(result.outcome, "failed")
        self.assertIn("1 usable frames", result.text())

    def test_broken_notifier_does_not_crash_check(self):
        class Broken:
            def __getattr__(self, name):
                def f(*a):
                    raise RuntimeError("boom")
                return f
        self.cam.mode = "person"
        self.make_watcher(Broken())._check(manual=True)

    def test_state_and_who_survive_restart(self):
        self.say(ADMIN, "/off", "Arshia")
        w2 = self.make_watcher()
        self.assertFalse(w2.enabled)
        self.assertEqual(w2.changed_by, "Arshia")
        self.assertIsNotNone(w2.changed_at)


class JoinTests(Base):
    def test_extra_member_fields_are_tolerated(self):
        path = self.data / "members-demo.json"
        path.write_text('{"members":{"2":{"chat_id":"2","name":"Sara","note":"extra"}}}')
        self.assertEqual(MemberStore(path, ADMIN).role("2"), "member")

    def test_invalid_members_store_is_not_reset(self):
        path = self.data / "members-demo.json"
        for payload in ("[]", "{bad", '{"members":{"2":{"chat_id":"3","name":"Sara"}}}'):
            with self.subTest(payload=payload):
                path.write_text(payload)
                with self.assertRaises(MembershipError):
                    MemberStore(path, ADMIN)
                self.assertEqual(path.read_text(), payload)

    def test_stranger_request_goes_to_admin_with_buttons(self):
        out = self.say(SARA, "/start")
        self.assertIn("sent to the admin", self.to(out, SARA)[0]["text"])
        admin_msg = self.to(out, ADMIN)[0]
        self.assertIn("Sara wants to use house-watch", admin_msg["text"])
        self.assertEqual(admin_msg["buttons"][0][0][1], f"approve:{SARA}")
        self.assertEqual(self.members.role(SARA), "pending")
        self.assertIn("still waiting", self.say(SARA, "/on")[0]["text"])
        self.assertTrue(self.w.enabled, "pending user cannot switch off")

    def test_approve_welcomes_and_tells_other_members(self):
        self.join(BOB, "Bob")
        self.say(SARA, "/start")
        out = self.tap(ADMIN, f"approve:{SARA}")
        self.assertEqual(self.members.role(SARA), "member")
        self.assertIn("Welcome", self.to(out, SARA)[0]["text"])
        self.assertIn("Sara joined", self.to(out, BOB)[0]["text"])
        self.assertTrue(any(m["kind"] == "edit" and "approved" in m["text"] for m in out))

    def test_only_admin_can_press_buttons(self):
        self.join(BOB, "Bob")
        self.say(EVE, "/start", "Eve")
        out = self.tap(BOB, f"approve:{EVE}")
        self.assertEqual(out, [{"kind": "answer", "text": "Only the admin can do this."}])
        self.assertEqual(self.members.role(EVE), "pending")

    def test_denied_person_is_ignored_until_unblocked(self):
        self.say(EVE, "/start", "Eve")
        out = self.tap(ADMIN, f"deny:{EVE}")
        self.assertIn("declined", self.to(out, EVE)[0]["text"])
        self.assertEqual(self.say(EVE, "/start", "Eve"), [], "blocked: no reply, no new request")
        self.tap(ADMIN, f"unblock:{EVE}")
        self.assertIsNone(self.members.role(EVE))

    def test_double_tap_is_harmless(self):
        self.say(SARA, "/start")
        self.tap(ADMIN, f"approve:{SARA}")
        out = self.tap(ADMIN, f"approve:{SARA}")
        self.assertEqual(out, [{"kind": "answer", "text": "Already handled."}])

    def test_pending_limit(self):
        for i in range(MemberStore.MAX_PENDING):
            self.say(str(100 + i), "/start", f"P{i}")
        out = self.say("200", "/start", "Late")
        self.assertIn("too many requests", out[0]["text"])

    def test_groups_are_ignored(self):
        self.bot.handle_message(msg("-100", "/off", chat_type="group"))
        self.assertEqual(self.api.take(), [])
        self.assertTrue(self.w.enabled)

    def test_remove_member(self):
        self.join(SARA, "Sara")
        self.join(BOB, "Bob")
        out = self.tap(ADMIN, f"remove:{SARA}")
        self.assertIn("removed", self.to(out, SARA)[0]["text"])
        self.assertIn("Sara was removed", self.to(out, BOB)[0]["text"])
        self.assertIsNone(self.members.role(SARA))
        self.assertNotIn(SARA, self.members.recipients())

    def test_members_command_admin_only(self):
        self.join(SARA, "Sara")
        out = self.say(ADMIN, "/members", "Arshia")
        self.assertTrue(any(m["buttons"] == [[("Remove", f"remove:{SARA}")]] for m in out))
        out = self.say(SARA, "/members")
        self.assertIn("Commands:", out[0]["text"])
        self.assertNotIn("/members", out[0]["text"])

    def test_members_survive_restart(self):
        self.join(SARA, "Sara")
        again = MemberStore(self.data / "members.json", ADMIN)
        self.assertEqual(again.role(SARA), "member")
        self.assertEqual(json.loads((self.data / "members.json").read_text())
                         ["members"][SARA]["name"], "Sara")


class SharedStateTests(Base):
    def setUp(self):
        super().setUp()
        self.join(SARA, "Sara")
        self.join(BOB, "Bob")
        self.api.take()

    def test_member_off_notifies_everyone_else(self):
        out = self.say(SARA, "/off")
        self.assertFalse(self.w.enabled)
        self.assertIn("Watching OFF", self.to(out, SARA)[0]["text"])
        self.assertIn("Sara turned watching OFF", self.to(out, ADMIN)[0]["text"])
        self.assertIn("Sara turned watching OFF", self.to(out, BOB)[0]["text"])
        self.assertEqual(len(out), 3)

    def test_second_off_says_who_did_it(self):
        self.say(SARA, "/off")
        out = self.say(BOB, "/off", "Bob")
        self.assertEqual(len(out), 1)
        self.assertIn("already OFF", out[0]["text"])
        self.assertIn("by Sara", out[0]["text"])

    def test_on_triggers_check_and_result_goes_to_switcher(self):
        self.say(SARA, "/off")
        out = self.say(BOB, "/on", "Bob")
        self.assertIn("Bob turned watching ON", self.to(out, SARA)[0]["text"])
        self.assertTrue(self.w._check_now.is_set())
        self.w._run_next_check()
        out = self.api.take()
        self.assertEqual([m["chat"] for m in out], [BOB])
        self.assertIn("nobody seen", out[0]["text"])

    def test_status_shows_who(self):
        self.say(SARA, "/off")
        out = self.say(BOB, "/status", "Bob")
        self.assertIn("Watching: OFF (since", out[0]["text"])
        self.assertIn("by Sara", out[0]["text"])
        self.assertNotIn("Members:", out[0]["text"])
        self.assertIn("Members: 2", self.say(ADMIN, "/status", "Arshia")[0]["text"])

    def test_alert_reaches_everyone_with_one_upload(self):
        self.cam.mode = "person"
        self.w._check(False)
        out = self.api.take()
        photos = [m for m in out if m["kind"] == "photo"]
        self.assertEqual(sorted(m["chat"] for m in photos), sorted([ADMIN, SARA, BOB]))
        self.assertEqual(self.api.uploads, 1, "photo uploaded once, then re-sent by file_id")
        descs = [m for m in out if "One person" in m["text"]]
        self.assertEqual(len(descs), 3)
        self.assertTrue(all(d["reply_to"] for d in descs))

    def test_all_clear_and_warnings_reach_everyone(self):
        self.cam.mode = "fail"
        self.w._check(False)
        self.w._check(False)
        out = self.api.take()
        self.assertEqual(sorted(m["chat"] for m in out), sorted([ADMIN, SARA, BOB]))

    def test_manual_check_result_only_to_requester(self):
        self.w.request_check(by=self.members.list("members")[0])
        self.w._run_next_check()
        out = self.api.take()
        self.assertEqual([m["chat"] for m in out], [SARA])

    def test_off_cancels_pending_on_check_but_allows_explicit_check(self):
        self.w.disable()
        self.w.enable()
        self.w.disable()
        self.assertFalse(self.w._run_next_check())
        self.assertIsNone(self.w.status().last)
        self.assertTrue(self.w.request_check(video=False))
        self.assertFalse(self.w.request_check(video=False))
        self.assertTrue(self.w._run_next_check())
        self.assertIsNotNone(self.w.status().last)


class CheckVideoTests(Base):
    def setUp(self):
        super().setUp()
        self.join(SARA, "Sara")
        self.join(BOB, "Bob")
        self.api.take()

    def test_check_sends_video_only_to_asker(self):
        out = self.say(SARA, "/check")
        self.assertIn("video follow", out[0]["text"])
        out = self.run_requested_check()
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["kind"], out[0]["chat"]), ("video", SARA))
        self.assertIn("nobody seen", out[0]["text"])
        self.assertEqual(out[0]["size"], len(b"MP4DATA"))

    def test_check_with_person_alerts_everyone_and_asker_gets_video(self):
        self.cam.mode = "person"
        self.say(SARA, "/check")
        out = self.run_requested_check()
        photos = [m["chat"] for m in out if m["kind"] == "photo"]
        self.assertEqual(sorted(photos), sorted([ADMIN, SARA, BOB]))
        videos = [m for m in out if m["kind"] == "video"]
        self.assertEqual([v["chat"] for v in videos], [SARA])
        self.assertIn("PERSON seen", videos[0]["text"])

    def test_scheduled_check_and_on_do_not_record(self):
        self.w._check(False)
        self.say(SARA, "/off")
        self.say(SARA, "/on")
        self.run_requested_check()
        self.assertEqual(self.cam.recorded, 0)

    def test_recording_failure_still_reports(self):
        self.cam.record_fail = True
        self.say(SARA, "/check")
        out = self.run_requested_check()
        self.assertEqual(out[0]["kind"], "msg")
        self.assertIn("nobody seen", out[0]["text"])
        self.assertIn("No video: TimeoutError", out[0]["text"])

    def test_video_rejected_falls_back_to_file(self):
        self.api.video_fail = True
        self.say(SARA, "/check")
        out = self.run_requested_check()
        self.assertEqual(out[0]["kind"], "document")
        self.assertTrue(out[0]["filename"].endswith(".mp4"))


class RejectedTokenTests(Base):
    def test_rejected_token_stops_polling_and_fails_the_heartbeat(self):
        class Stop(Exception):
            pass

        class Rejected(FakeAPI):
            polls = 0

            def updates(self, offset, timeout=50):
                self.polls += 1
                raise TelegramAuthError("getUpdates", "HTTP 401 Unauthorized")

        api, on_auth_error = Rejected(), mock.Mock(side_effect=Stop)
        bot = TelegramBot(api, self.members, self.w, self.notifier, on_auth_error=on_auth_error)
        logging.disable(logging.NOTSET)
        with self.assertLogs("house-watch", "ERROR") as logs, self.assertRaises(Stop):
            bot.poll_forever()
        self.assertEqual(api.polls, 1, "no retry loop: the token will not fix itself")
        self.assertIn("HTTP 401", logs.output[0])
        on_auth_error.assert_called_once()

    def test_other_errors_keep_polling(self):
        class Flaky(FakeAPI):
            polls = 0

            def updates(self, offset, timeout=50):
                self.polls += 1
                if self.polls == 1:
                    raise RuntimeError("telegram getUpdates: HTTP 502 Bad Gateway")
                return []

        def stop_polling():   # reached when the second poll starts
            raise KeyboardInterrupt

        with mock.patch("housewatch.notify.telegram.bot.time.sleep"), self.assertRaises(KeyboardInterrupt):
            TelegramBot(Flaky(), on_poll=stop_polling).poll_forever()
        self.assertEqual(self.api.take(), [])


class SetupModeTests(unittest.TestCase):
    def setUp(self):
        silence_logs()

    def tearDown(self):
        logging.disable(logging.NOTSET)

    def test_setup_mode_tells_chat_id_without_a_machine_specific_path(self):
        api = FakeAPI()
        TelegramBot(api).handle_message(msg("42", "/start"))
        text = api.take()[0]["text"]
        self.assertIn("Your chat id is 42", text)
        self.assertIn("TELEGRAM_CHAT_ID=", text)
        self.assertNotIn("~/", text, "the reply must not contain the author's home path")


if __name__ == "__main__":
    unittest.main()
