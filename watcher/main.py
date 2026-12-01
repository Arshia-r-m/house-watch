#!/usr/bin/env python3
"""house-watch entry point: builds the parts from config and starts them.

Every CHECK_INTERVAL s (while enabled): look through the webcam for
CAPTURE_SECONDS s, detect people (YOLO26n), alert with a photo and a local-model
description (Qwen3.5-2B) via Telegram; hourly all-clear when nobody was seen.

  python main.py                     normal service
  python main.py --check-camera     verify the configured stream and read one frame
  python main.py --once [--describe] one test check, no Telegram; writes DATA_DIR/test.jpg
"""
import logging
import sys
import threading
import time
from urllib.error import HTTPError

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
        log.error("No usable camera frames")
        return 1
    img, dets = best or (cap.frames[-1][1], [])
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    (config.DATA_DIR / "test.jpg").write_bytes(to_jpeg(annotate(img, dets)))
    if describe and describer is None:
        print("no description: off (DESCRIBE=false in .env)")
    elif describe:
        t1 = time.monotonic()
        print("description:", describer.describe(img), f"({time.monotonic() - t1:.0f}s)")
    return 0


def check_camera(camera):
    """Read one snapshot without loading the models, saving media or using Telegram."""
    try:
        image = camera.grab()
    except HTTPError as error:
        with error:
            log.error("Camera returned HTTP %s; check STREAM, camera credentials and snapshot access",
                      error.code)
        return 1
    except (OSError, ValueError):
        log.error("Could not read a camera snapshot; check GO2RTC_URL and the configured stream")
        return 1
    log.info("Read a %s×%s camera snapshot", *image.size)
    return 0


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
    once = "--once" in sys.argv
    camera_only = "--check-camera" in sys.argv
    if not config.STREAM:
        message = "STREAM is not set in .env (the name of the go2rtc stream to look through)"
        if once or camera_only:
            log.error("%s", message)
            return 2
        idle(message)
        return
    camera = Camera(config.GO2RTC_URL, config.GO2RTC_USER, config.GO2RTC_PASSWORD,
                    config.STREAM, config.DARK_LEVEL)
    if camera_only:
        return check_camera(camera)
    detector = PersonDetector(config.MODEL_XML, config.MIN_CONF, threads=config.DETECTOR_THREADS)
    describer = (Describer(config.LLM_URL, extra_body=config.LLM_EXTRA_BODY)
                 if config.DESCRIBE else None)

    if once:
        return test_once(camera, detector, describer, "--describe" in sys.argv)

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
             len(members.list("members")), "on" if describer is not None else "off")
    bot = TelegramBot(api, members, watcher, notifier, on_poll=beat.touch, on_auth_error=beat.fail)
    bot.setup_menu()
    threading.Thread(target=bot.poll_forever, daemon=True).start()
    watcher.run_forever()


if __name__ == "__main__":
    sys.exit(main())
