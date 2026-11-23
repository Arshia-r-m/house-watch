#!/usr/bin/env python3
"""house-watch: periodic person check on the home webcam, reported via Telegram.

Every CHECK_INTERVAL seconds (while enabled):
  1. grab a frame from go2rtc every FRAME_EVERY s for CAPTURE_SECONDS s
  2. run YOLO26n (OpenVINO, CPU) on each frame, keep "person" detections
  3. person seen  -> send the clearest frame to Telegram at once, then ask the
                     local Qwen3.5 model (llama.cpp) to describe it and send that
                     as a reply
     nobody seen  -> counted; once an hour with no person, send an all-clear
Telegram commands (only from TELEGRAM_CHAT_ID): /on /off /status /check /help

Run with --once to do a single check without Telegram (for testing).
"""
import base64
import io
import json
import logging
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
import openvino as ov
from PIL import Image, ImageDraw

log = logging.getLogger("house-watch")

# ---- settings (environment variables, defaults in brackets) -----------------
GO2RTC_URL = os.environ.get("GO2RTC_URL", "http://go2rtc:1984")
GO2RTC_USER = os.environ.get("GO2RTC_USER", "unico")
GO2RTC_PASSWORD = os.environ.get("GO2RTC_PASSWORD", "")
STREAM = os.environ.get("STREAM", "laptop")
LLM_URL = os.environ.get("LLM_URL", "http://llm:8080")
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
CHECK_INTERVAL = int(os.environ.get("CHECK_INTERVAL", "300"))      # s between checks
CAPTURE_SECONDS = int(os.environ.get("CAPTURE_SECONDS", "20"))     # s of looking per check
FRAME_EVERY = float(os.environ.get("FRAME_EVERY", "2"))            # s between frames
SUMMARY_INTERVAL = int(os.environ.get("SUMMARY_INTERVAL", "3600")) # all-clear period
MIN_CONF = float(os.environ.get("MIN_CONF", "0.5"))                # person confidence
DARK_LEVEL = float(os.environ.get("DARK_LEVEL", "12"))             # mean brightness 0-255
KEEP_ALERT_DAYS = int(os.environ.get("KEEP_ALERT_DAYS", "30"))
MODEL_XML = os.environ.get("MODEL_XML", "/models/yolo26n_openvino_model/yolo26n.xml")
DATA = Path(os.environ.get("DATA_DIR", "/data"))
STATE_FILE = DATA / "state.json"
ALERT_DIR = DATA / "alerts"

DESCRIBE_PROMPT = (
    "This is a frame from an indoor home security camera. A person detector "
    "flagged it. In at most 3 short sentences say: how many people are visible, "
    "what they look like (clothing, build), what they are doing (entering, "
    "walking, standing, carrying something) and whether anything looks "
    "suspicious. Do not guess who they are. If you see no person, say so."
)


def now_str(fmt="%H:%M:%S"):
    return datetime.now().strftime(fmt)


# ---- camera -----------------------------------------------------------------
def grab_frame():
    """One JPEG frame from go2rtc's snapshot endpoint, as a PIL image."""
    url = f"{GO2RTC_URL}/api/frame.jpeg?src={urllib.parse.quote(STREAM)}"
    auth = base64.b64encode(f"{GO2RTC_USER}:{GO2RTC_PASSWORD}".encode()).decode()
    req = urllib.request.Request(url, headers={"Authorization": f"Basic {auth}"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return Image.open(io.BytesIO(r.read())).convert("RGB")


def capture():
    """Frames for CAPTURE_SECONDS. Returns (frames, n_dark, last_error)."""
    frames, dark, err = [], 0, None
    end = time.monotonic() + CAPTURE_SECONDS
    while time.monotonic() < end:
        t0 = time.monotonic()
        try:
            img = grab_frame()
            if np.asarray(img.convert("L")).mean() < DARK_LEVEL:
                dark += 1  # black warm-up frame, or room is dark
            else:
                frames.append((now_str(), img))
        except Exception as e:  # noqa: BLE001 - keep trying for the whole window
            err = f"{type(e).__name__}: {e}"
        time.sleep(max(0.0, FRAME_EVERY - (time.monotonic() - t0)))
    return frames, dark, err


# ---- person detector (YOLO26n, OpenVINO) ------------------------------------
class Detector:
    SIZE = 640

    def __init__(self, xml):
        core = ov.Core()
        # 2 threads: a frame takes ~30-60 ms; no need to occupy the whole CPU
        self.model = core.compile_model(xml, "CPU", {"INFERENCE_NUM_THREADS": "2"})
        self.out = self.model.output(0)

    def detect(self, img):
        """List of (score, (x1, y1, x2, y2)) for people, in image pixels."""
        w, h = img.size
        s = self.SIZE / max(w, h)
        nw, nh = round(w * s), round(h * s)
        px, py = (self.SIZE - nw) // 2, (self.SIZE - nh) // 2
        canvas = Image.new("RGB", (self.SIZE, self.SIZE), (114, 114, 114))
        canvas.paste(img.resize((nw, nh), Image.BILINEAR), (px, py))
        x = np.asarray(canvas, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
        p = self.model([x])[self.out][0]  # (84, 8400): cx, cy, w, h, 80 class scores
        if p.shape[0] < p.shape[1]:
            p = p.T                       # -> (8400, 84)
        scores = p[:, 4]                  # class 0 = person
        keep = scores >= MIN_CONF
        if not keep.any():
            return []
        b, sc = p[keep, :4], scores[keep]
        x1 = (b[:, 0] - b[:, 2] / 2 - px) / s
        y1 = (b[:, 1] - b[:, 3] / 2 - py) / s
        x2 = (b[:, 0] + b[:, 2] / 2 - px) / s
        y2 = (b[:, 1] + b[:, 3] / 2 - py) / s
        boxes = np.stack([x1, y1, x2, y2], 1).clip(0, [w, h, w, h])
        return [(float(sc[i]), tuple(boxes[i].tolist())) for i in nms(boxes, sc)]


def nms(boxes, scores, iou=0.5):
    """Drop boxes that overlap a higher-scoring box by more than `iou`."""
    order, keep = scores.argsort()[::-1], []
    area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    while order.size:
        i, rest = order[0], order[1:]
        keep.append(i)
        xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
        yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
        xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
        yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        order = rest[inter / (area[i] + area[rest] - inter + 1e-9) <= iou]
    return keep


def jpeg(img, max_side=None, quality=85):
    if max_side:
        img = img.copy()
        img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def annotate(img, dets):
    img = img.copy()
    d = ImageDraw.Draw(img)
    for score, (x1, y1, x2, y2) in dets:
        d.rectangle([x1, y1, x2, y2], outline=(255, 40, 40), width=3)
        d.text((x1 + 4, y1 + 4), f"person {score:.0%}", fill=(255, 40, 40))
    return img


# ---- local vision-language model (llama.cpp server, Qwen3.5-2B) -------------
def describe(img):
    data_uri = "data:image/jpeg;base64," + base64.b64encode(jpeg(img, 768)).decode()
    body = {
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": data_uri}},
            {"type": "text", "text": DESCRIBE_PROMPT},
        ]}],
        "max_tokens": 200,
        "temperature": 0.2,
        "chat_template_kwargs": {"enable_thinking": False},  # answer directly
    }
    req = urllib.request.Request(
        f"{LLM_URL}/v1/chat/completions", data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=240) as r:
        return json.load(r)["choices"][0]["message"]["content"].strip()


# ---- Telegram ---------------------------------------------------------------
class Telegram:
    """Minimal Bot API client. Errors never include the URL (it holds the token)."""

    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"

    def call(self, method, params=None, files=None, timeout=30):
        params = {k: v for k, v in (params or {}).items() if v is not None}
        if files:
            boundary = uuid.uuid4().hex
            parts = []
            for k, v in params.items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"'
                             f"\r\n\r\n{v}\r\n".encode())
            for k, (name, blob, ctype) in files.items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; '
                             f'filename="{name}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()
                             + blob + b"\r\n")
            data = b"".join(parts) + f"--{boundary}--\r\n".encode()
            headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        else:
            data = urllib.parse.urlencode(params).encode()
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
        req = urllib.request.Request(self.base + method, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)["result"]
        except urllib.error.HTTPError as e:
            try:
                desc = json.load(e).get("description", "")
            except Exception:  # noqa: BLE001
                desc = ""
            raise RuntimeError(f"telegram {method}: HTTP {e.code} {desc}") from None
        except urllib.error.URLError as e:
            raise RuntimeError(f"telegram {method}: {e.reason}") from None

    def send(self, chat, text, reply_to=None):
        return self.call("sendMessage", {"chat_id": chat, "text": text,
                                         "reply_to_message_id": reply_to})

    def photo(self, chat, blob, caption):
        return self.call("sendPhoto", {"chat_id": chat, "caption": caption[:1024]},
                         files={"photo": ("alert.jpg", blob, "image/jpeg")}, timeout=60)


# ---- the service ------------------------------------------------------------
class Watcher:
    def __init__(self, detector, tg):
        self.det, self.tg = detector, tg
        self.lock = threading.Lock()          # one check at a time
        self.check_now = threading.Event()    # set by /check and /on
        self.enabled = self.load_state().get("enabled", True)
        self.fail_streak, self.fail_alerted = 0, False
        self.last = "no check yet"
        self.next_at = time.time()
        self.reset_period()

    # state survives restarts (only the on/off switch)
    def load_state(self):
        try:
            return json.loads(STATE_FILE.read_text())
        except (OSError, ValueError):
            return {}

    def save_state(self):
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"enabled": self.enabled}))
        tmp.replace(STATE_FILE)

    def reset_period(self):
        self.period = {"start": time.time(), "checks": 0, "people": 0, "failed": 0, "dark": 0}

    def notify(self, text, reply_to=None):
        try:
            return self.tg.send(TG_CHAT, text, reply_to)
        except Exception as e:  # noqa: BLE001
            log.error("could not send telegram message: %s", e)

    # one check: look, detect, report
    def run_check(self, manual=False):
        with self.lock:
            t0 = time.monotonic()
            frames, dark, err = capture()
            p = self.period
            p["checks"] += 1
            if not frames:
                if dark and not err:
                    p["dark"] += 1
                    self.last = f"{now_str()}: too dark to see ({dark} dark frames)"
                    self.fail_streak = 0
                else:
                    p["failed"] += 1
                    self.fail_streak += 1
                    self.last = f"{now_str()}: FAILED, {err}"
                log.info("check: %s", self.last)
                if self.fail_streak >= 2 and not self.fail_alerted:
                    self.fail_alerted = True
                    self.notify(f"⚠️ Camera checks are failing: {err}\n"
                                "I'll tell you when they work again.")
                if manual:
                    self.notify(f"Manual check: {self.last}")
                return
            if self.fail_alerted:
                self.notify("✅ Camera checks are working again.")
            self.fail_streak, self.fail_alerted = 0, False

            hits = [(t, img, d) for t, img, d in
                    ((t, img, self.det.detect(img)) for t, img in frames) if d]
            took = time.monotonic() - t0
            if not hits:
                self.last = f"{now_str()}: nobody seen ({len(frames)} frames)"
                log.info("check: %s, %.1fs", self.last, took)
                if manual:
                    self.notify(f"✅ Manual check: nobody seen ({len(frames)} frames).")
                return

            p["people"] += 1
            t, img, dets = max(hits, key=lambda h: max(s for s, _ in h[2]))
            best = max(s for s, _ in dets)
            self.last = (f"{now_str()}: PERSON seen in {len(hits)}/{len(frames)} frames "
                         f"(best {best:.0%})")
            log.warning("check: %s", self.last)
            marked = annotate(img, dets)
            ALERT_DIR.mkdir(parents=True, exist_ok=True)
            (ALERT_DIR / f"{now_str('%Y-%m-%d_%H%M%S')}.jpg").write_bytes(jpeg(marked))
            caption = (f"🚨 Person detected at {t}\n"
                       f"{len(dets)} person(s) in the clearest frame; seen in "
                       f"{len(hits)} of {len(frames)} frames (confidence {best:.0%}).\n"
                       "Description follows…")
            msg_id = None
            try:
                msg_id = self.tg.photo(TG_CHAT, jpeg(marked, 1280), caption)["message_id"]
            except Exception as e:  # noqa: BLE001
                log.error("could not send alert photo: %s", e)
                self.notify(caption)
            try:
                text = describe(img)
            except Exception as e:  # noqa: BLE001
                text = f"(no description: the local model failed: {type(e).__name__}: {e})"
            log.info("description: %s", text)
            self.notify(f"🧠 {text}", reply_to=msg_id)

    def maybe_summary(self):
        p = self.period
        if time.time() - p["start"] < SUMMARY_INTERVAL:
            return
        if self.enabled and p["people"] == 0 and p["checks"]:
            since = datetime.fromtimestamp(p["start"]).strftime("%H:%M")
            lines = [f"🟢 All clear {since}–{now_str('%H:%M')}: "
                     f"{p['checks']} checks, nobody seen."]
            if p["dark"]:
                lines.append(f"🌙 {p['dark']} check(s) were too dark to see anything.")
            if p["failed"]:
                lines.append(f"⚠️ {p['failed']} check(s) failed (camera unreachable).")
            self.notify("\n".join(lines))
        self.reset_period()

    def prune_alerts(self):
        cutoff = time.time() - KEEP_ALERT_DAYS * 86400
        for f in ALERT_DIR.glob("*.jpg"):
            if f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)

    def schedule_loop(self):
        while True:
            manual = self.check_now.wait(max(0.0, self.next_at - time.time()))
            self.check_now.clear()
            if manual or self.enabled:
                try:
                    self.run_check(manual)
                except Exception:  # noqa: BLE001
                    log.exception("check crashed")
            if not manual or time.time() >= self.next_at:
                self.next_at = time.time() + CHECK_INTERVAL
            self.maybe_summary()
            self.prune_alerts()

    # Telegram commands
    def handle(self, msg):
        chat = str(msg.get("chat", {}).get("id", ""))
        words = (msg.get("text") or "").split()
        cmd = words[0].split("@")[0].lower() if words else ""
        if not TG_CHAT:
            log.warning("setup: message from chat id %s", chat)
            self.tg.send(chat, f"Setup mode. Your chat id is {chat}.\n"
                               "Put TELEGRAM_CHAT_ID=<that number> in "
                               "~/Services/house-watch/.env and restart the service.")
            return
        if chat != TG_CHAT:
            log.warning("ignored message from unknown chat %s", chat)
            return
        if cmd == "/on":
            self.enabled = True
            self.save_state()
            self.reset_period()
            self.notify("👁 Watching ON: checking every "
                        f"{CHECK_INTERVAL // 60} min, all-clear every hour. Checking now…")
            self.check_now.set()
        elif cmd == "/off":
            self.enabled = False
            self.save_state()
            self.notify("💤 Watching OFF: no camera checks and no messages until /on.")
        elif cmd == "/check":
            busy = self.lock.locked()
            self.notify("Already checking, the result follows." if busy
                        else f"Checking now ({CAPTURE_SECONDS} s)…")
            if not busy:
                self.check_now.set()
        elif cmd == "/status":
            nxt = (f"next check in {max(0, int(self.next_at - time.time())) // 60} min"
                   if self.enabled else "no checks scheduled")
            p = self.period
            self.notify(f"Watching: {'ON' if self.enabled else 'OFF'} ({nxt})\n"
                        f"Last check: {self.last}\n"
                        f"This period: {p['checks']} checks, {p['people']} with a person, "
                        f"{p['dark']} dark, {p['failed']} failed.")
        else:
            self.notify("Commands:\n/on – start watching\n/off – stop watching\n"
                        "/check – check right now\n/status – show state")

    def poll_loop(self):
        offset = None
        while True:
            try:
                updates = self.tg.call("getUpdates", {
                    "timeout": 50, "offset": offset,
                    "allowed_updates": json.dumps(["message"])}, timeout=65)
                for u in updates:
                    offset = u["update_id"] + 1
                    if "message" in u:
                        try:
                            self.handle(u["message"])
                        except Exception:  # noqa: BLE001
                            log.exception("command failed")
            except Exception as e:  # noqa: BLE001
                log.warning("telegram poll failed: %s", e)
                time.sleep(10)


def main():
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(message)s")
    det = Detector(MODEL_XML)

    if "--once" in sys.argv:  # test mode: one check, no Telegram
        t0 = time.monotonic()
        frames, dark, err = capture()
        print(f"captured {len(frames)} usable frames, {dark} dark, error={err}, "
              f"{time.monotonic() - t0:.1f}s")
        best = None
        for t, img in frames:
            t1 = time.monotonic()
            d = det.detect(img)
            print(f"  {t} {img.size} people={[round(s, 2) for s, _ in d]} "
                  f"{(time.monotonic() - t1) * 1000:.0f} ms")
            if d and (best is None or max(s for s, _ in d) > max(s for s, _ in best[1])):
                best = (img, d)
        if frames:
            img, d = best or (frames[-1][1], [])
            (DATA / "test.jpg").write_bytes(jpeg(annotate(img, d)))
            if "--describe" in sys.argv:
                t1 = time.monotonic()
                print("description:", describe(img), f"({time.monotonic() - t1:.0f}s)")
        return

    if not TG_TOKEN:
        # Wait instead of exiting, so Docker doesn't restart us in a tight loop.
        log.error("TELEGRAM_BOT_TOKEN is not set in ~/Services/house-watch/.env; "
                  "idle until it is (then run: docker compose up -d)")
        threading.Event().wait()
    DATA.mkdir(parents=True, exist_ok=True)
    w = Watcher(det, Telegram(TG_TOKEN))
    log.info("started: watching %s, every %ss, chat %s",
             "ON" if w.enabled else "OFF", CHECK_INTERVAL, TG_CHAT or "(setup mode)")
    threading.Thread(target=w.poll_loop, daemon=True).start()
    if TG_CHAT:
        w.notify(f"🏠 house-watch started. Watching is {'ON' if w.enabled else 'OFF'}. "
                 "Send /help for commands.")
        w.schedule_loop()
    else:
        threading.Event().wait()  # setup mode: only answer with the chat id


if __name__ == "__main__":
    main()
