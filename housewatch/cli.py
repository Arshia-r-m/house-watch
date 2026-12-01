"""house-watch entry point: builds the parts from the settings and starts them.

Every CHECK_INTERVAL s (while enabled): look through the webcam for
CAPTURE_SECONDS s, detect people (YOLO26n), alert with a photo and (unless
DESCRIBE=false) a local-model description via Telegram; an all-clear message
every SUMMARY_INTERVAL s when nobody was seen.

    python -m housewatch                      the normal service
    python -m housewatch --once [--describe]  one test check, no Telegram;
                                              writes test.jpg to the data folder
"""
import argparse
import logging
import sys
import threading
import time
from urllib.error import HTTPError

from housewatch import heartbeat
from housewatch.camera import Camera
from housewatch.camera.camera import CameraError
from housewatch.config import Settings, SettingsError, load_settings
from housewatch.core import Watcher
from housewatch.describe import Describer
from housewatch.detect import PersonDetector
from housewatch.doctor import run_doctor
from housewatch.imaging import annotate, to_jpeg
from housewatch.members import MemberStore
from housewatch.notify.telegram import (TelegramAPI, TelegramAuthError, TelegramBot,
                                         TelegramError, TelegramNotifier)

log = logging.getLogger("house-watch")


def wire(settings: Settings):
    """The parts the core needs, built from the settings: (camera, detector,
    describer). The describer is None when description is switched off."""
    camera = Camera(settings.go2rtc_url, settings.go2rtc_user, settings.go2rtc_password,
                    settings.stream, settings.dark_level)
    detector = PersonDetector(settings.model_xml, settings.min_conf, settings.detector_threads)
    describer = (Describer(settings.llm_url, extra_body=settings.llm_extra_body)
                 if settings.describe else None)
    return camera, detector, describer


def test_once(settings: Settings, parts, describe):
    """One check printed to the console, for testing the camera and models."""
    camera, detector, describer = parts
    t0 = time.monotonic()
    cap = camera.capture(settings.capture_seconds, settings.frame_every)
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
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    print(f"saved {settings.data_dir / 'test.jpg'}")
    (settings.data_dir / "test.jpg").write_bytes(to_jpeg(annotate(img, dets)))
    if describe and describer is None:
        print("no description: off (DESCRIBE=false in .env)")
    elif describe:
        t1 = time.monotonic()
        print("description:", describer.describe(img), f"({time.monotonic() - t1:.0f}s")
    return 0


def check_camera(camera):
    """Fetch one snapshot without retaining or uploading it."""
    try:
        image = camera.grab()
    except CameraError as error:
        log.error("%s", error)
        return 1
    except HTTPError as error:
        with error:
            log.error("Camera returned HTTP %s; check STREAM, camera credentials and snapshot access", error.code)
        return 1
    except (OSError, ValueError):
        log.error("Could not read a camera snapshot; check GO2RTC_URL and STREAM")
        return 1
    log.info("Read a %s×%s camera snapshot", *image.size)
    return 0


def idle(reason):
    """Log why the watcher cannot work, then wait instead of exiting (Docker would
    restart us in a tight loop). No heartbeat meanwhile: the healthcheck turns unhealthy."""
    log.error("%s; fix .env and run: docker compose up -d", reason)
    threading.Event().wait()


def verify_token(api: TelegramAPI) -> bool:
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


def serve(settings: Settings, parts):
    """The normal service: Telegram bot in a thread, the watcher in this thread."""
    camera, detector, describer = parts
    if not settings.telegram_bot_token:
        idle("TELEGRAM_BOT_TOKEN is not set in .env in the project folder (start from .env.example)")

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    api = TelegramAPI(settings.telegram_bot_token)
    if not verify_token(api):
        threading.Event().wait()   # nothing can be sent until the token is replaced
    beat = heartbeat.Heartbeat()
    chat = settings.telegram_chat_id

    if not chat:  # setup mode: only answer with the chat id
        log.info("started in setup mode (no TELEGRAM_CHAT_ID)")
        TelegramBot(api, on_poll=beat.touch, on_auth_error=beat.fail).poll_forever()
        return

    members = MemberStore(settings.data_dir / "members.json", admin_id=chat)
    notifier = TelegramNotifier(api, members)
    watcher = Watcher(
        camera, detector, describer, notifier,
        check_interval=settings.check_interval, capture_seconds=settings.capture_seconds,
        frame_every=settings.frame_every, summary_interval=settings.summary_interval,
        data_dir=settings.data_dir, keep_alert_days=settings.keep_alert_days,
        on_loop=beat.touch)
    log.info("started: watching %s, every %ss, admin %s, %d member(s), description %s",
             "ON" if watcher.enabled else "OFF", settings.check_interval, chat,
             len(members.list("members")), "on" if settings.describe else "off")
    bot = TelegramBot(api, members, watcher, notifier, on_poll=beat.touch, on_auth_error=beat.fail)
    bot.setup_menu()
    threading.Thread(target=bot.poll_forever, daemon=True).start()
    watcher.run_forever()


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="housewatch",
        description="Watch a camera from a home server: detect people locally and alert on Telegram.")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--doctor", action="store_true",
                      help="check storage, detector, camera and notification setup; send nothing")
    mode.add_argument("--check-camera", action="store_true", help="verify one snapshot without saving it")
    mode.add_argument("--once", action="store_true",
                   help="one test check printed to the console, no Telegram; writes test.jpg "
                        "to the data folder")
    p.add_argument("--describe", action="store_true",
                   help="with --once: also ask the local model for a description")
    return p


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        settings = load_settings()
    except SettingsError as e:
        if not (args.once or args.doctor or args.check_camera):
            idle(str(e))
        log.error("%s", e)
        return 2
    if args.doctor:
        return run_doctor(settings, camera_factory=Camera, detector_factory=PersonDetector,
                          telegram_factory=TelegramAPI)
    if not settings.stream:
        message = "STREAM is not set in .env (the name of the go2rtc stream to look through)"
        if args.once or args.check_camera:
            log.error("%s", message)
            return 2
        idle(message)
        return 2
    if args.check_camera:
        return check_camera(Camera(settings.go2rtc_url, settings.go2rtc_user,
                                   settings.go2rtc_password, settings.stream, settings.dark_level))
    parts = wire(settings)
    if args.once:
        return test_once(settings, parts, args.describe)
    serve(settings, parts)


if __name__ == "__main__":
    raise SystemExit(main())
