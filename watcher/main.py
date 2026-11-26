#!/usr/bin/env python3
"""house-watch entry point: builds the parts from config and starts them.

Every CHECK_INTERVAL s (while enabled): look through the webcam for
CAPTURE_SECONDS s, detect people (YOLO26n), alert with a photo and a local-model
description (Qwen3.5-2B) via Telegram; hourly all-clear when nobody was seen.

  python main.py                     normal service
  python main.py --once [--describe] one test check, no Telegram; writes DATA_DIR/test.jpg
"""
import logging
import sys
import threading
import time

import config
from camera import Camera
from core import Watcher
from describer import Describer
from detector import PersonDetector
import heartbeat
from imaging import annotate, to_jpeg
from members import MemberStore
from telegram_api import TelegramAPI, TelegramAuthError, TelegramError
from telegram_bot import TelegramBot, TelegramNotifier

log = logging.getLogger("house-watch")


def test_once(camera, detector, describer, describe):
    """One check printed to the console, for testing the camera and models."""
    t0 = time.monotonic()
    cap = camera.capture(config.CAPTURE_SECONDS, config.FRAME_EVERY)
    print(f"captured {len(cap.frames)} usable frames, {cap.dark} dark, "
          f"error={cap.error}, {time.monotonic() - t0:.1f}s")
    best = None
    for t, img in cap.frames:
        t1 = time.monotonic()
        dets = detector.detect(img)
        print(f"  {t} {img.size} people={[round(d.score, 2) for d in dets]} "
              f"{(time.monotonic() - t1) * 1000:.0f} ms")
        if dets and (best is None or dets[0].score > best[1][0].score):
            best = (img, dets)
    if not cap.frames:
        return
    img, dets = best or (cap.frames[-1][1], [])
    (config.DATA_DIR / "test.jpg").write_bytes(to_jpeg(annotate(img, dets)))
    if describe:
        if describer is None:
            print("no description: off (DESCRIBE=false in .env)")
            return
        t1 = time.monotonic()
        print("description:", describer.describe(img), f"({time.monotonic() - t1:.0f}s)")


def idle(reason):
    """Log why the watcher cannot work, then wait instead of exiting (Docker would
    restart us in a tight loop). No heartbeat meanwhile: the healthcheck turns unhealthy."""
    log.error("%s; fix .env and run: docker compose up -d", reason)
    threading.Event().wait()


def verify_token(api):
    """False when Telegram rejects the bot token (logged; the caller then idles).
    A network problem is only a warning: polling retries by itself."""
    try:
        me = api.get_me()
    except TelegramAuthError as e:
        log.error("Telegram rejected TELEGRAM_BOT_TOKEN (%s). Get a new token from @BotFather, "
                  "put it in .env and run: docker compose up -d", e)
        return False
    except TelegramError as e:
        log.warning("cannot reach Telegram yet (%s); will keep trying", e)
        return True
    log.info("telegram bot: @%s", me.get("username"))
    return True


def main():
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(message)s")
    if not config.STREAM and "--once" not in sys.argv:
        idle("STREAM is not set in .env (the name of the go2rtc stream to look through)")
    camera = Camera(config.GO2RTC_URL, config.GO2RTC_USER, config.GO2RTC_PASSWORD,
                    config.STREAM, config.DARK_LEVEL)
    detector = PersonDetector(config.MODEL_XML, config.MIN_CONF, config.DETECTOR_THREADS)
    describer = Describer(config.LLM_URL, extra_body=config.LLM_EXTRA_BODY) if config.DESCRIBE else None

    if "--once" in sys.argv:
        test_once(camera, detector, describer, "--describe" in sys.argv)
        return

    if not config.TELEGRAM_BOT_TOKEN:
        idle("TELEGRAM_BOT_TOKEN is not set in .env in the project folder (start from .env.example)")

    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    api = TelegramAPI(config.TELEGRAM_BOT_TOKEN)
    if not verify_token(api):
        threading.Event().wait()   # nothing can be sent until the token is replaced
    beat = heartbeat.Heartbeat()
    chat = config.TELEGRAM_CHAT_ID

    if not chat:  # setup mode: only answer with the chat id
        log.info("started in setup mode (no TELEGRAM_CHAT_ID)")
        TelegramBot(api, on_poll=beat.touch, on_auth_error=beat.fail).poll_forever()
        return

    members = MemberStore(config.DATA_DIR / "members.json", admin_id=chat)
    notifier = TelegramNotifier(api, members)
    watcher = Watcher(
        camera, detector, describer, notifier,
        check_interval=config.CHECK_INTERVAL, capture_seconds=config.CAPTURE_SECONDS,
        frame_every=config.FRAME_EVERY, summary_interval=config.SUMMARY_INTERVAL,
        data_dir=config.DATA_DIR, keep_alert_days=config.KEEP_ALERT_DAYS,
        on_loop=beat.touch)
    log.info("started: watching %s, every %ss, admin %s, %d member(s), description %s",
             "ON" if watcher.enabled else "OFF", config.CHECK_INTERVAL, chat,
             len(members.list("members")), "on" if config.DESCRIBE else "off")
    bot = TelegramBot(api, members, watcher, notifier, on_poll=beat.touch, on_auth_error=beat.fail)
    bot.setup_menu()
    threading.Thread(target=bot.poll_forever, daemon=True).start()
    watcher.run_forever()


if __name__ == "__main__":
    main()
