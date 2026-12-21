"""house-watch entry point: builds the parts from the settings and starts them.

Every CHECK_INTERVAL s (while enabled): look through the webcam for
CAPTURE_SECONDS s, detect people (YOLO26n), alert with a photo and (if
DESCRIBE=true) a local-model description via Telegram; a summary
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
from housewatch.camera.camera import CameraError, build_camera
from housewatch.config import Settings, SettingsError, load_settings
from housewatch.core import Watcher
from housewatch.describe import Describer
from housewatch.detect import PersonDetector
from housewatch.doctor import run_doctor
from housewatch.imaging import annotate, to_jpeg
from housewatch.members import MembershipError, MemberStore
from housewatch.notify.telegram import (TelegramAPI, TelegramAuthError, TelegramBot,
                                         TelegramError, TelegramNotifier)
from housewatch.notify.telegram.outbox import PhotoOutbox
from housewatch.notify.text import FanoutNotifier, TextNotifier

log = logging.getLogger("house-watch")


def wire(settings: Settings):
    """The parts the core needs, built from the settings: (camera, detector,
    describer). The describer is None when description is switched off."""
    camera = build_camera(settings)
    detector = PersonDetector(settings.model_xml, settings.min_conf, settings.detector_threads)
    describer = (Describer(settings.llm_url, timeout=settings.verify_timeout,
                           extra_body=settings.llm_extra_body)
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
        description = describer.describe(img, [d.box for d in dets])
        print("description:", description.text, f"(person_present={description.person_present}; "
              f"{time.monotonic() - t1:.0f}s)")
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
    """Run the watcher, with Telegram control in a thread when configured."""
    camera, detector, describer = parts
    sinks = []
    if settings.ntfy_url:
        sinks.append(TextNotifier(settings.ntfy_url, token=settings.ntfy_token))
    if settings.webhook_url:
        sinks.append(TextNotifier(settings.webhook_url, token=settings.webhook_token, webhook=True))
    if not settings.telegram_bot_token and not sinks:
        idle("No notification channel configured (start from .env.example)")
        return
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    beat = heartbeat.Heartbeat()
    api = TelegramAPI(settings.telegram_bot_token) if settings.telegram_bot_token else None
    if api is not None and not verify_token(api):
        if not sinks:
            threading.Event().wait()
            return
        log.warning("Continuing with configured text notification channels")
        api = None
    telegram = None
    if api is not None:
        chat = settings.telegram_chat_id
        if not chat:
            log.info("started in setup mode (no TELEGRAM_CHAT_ID)")
            TelegramBot(api, on_poll=beat.touch, on_auth_error=beat.fail).poll_forever()
            return
        try:
            members = MemberStore(settings.data_dir / "members.json", admin_id=chat)
        except MembershipError as error:
            idle(str(error))
            return
        outbox = (PhotoOutbox(settings.data_dir / "telegram-outbox.db", api, members)
                  if settings.telegram_photo_outbox else None)
        telegram = TelegramNotifier(api, members, outbox=outbox)
        if outbox:
            threading.Thread(target=outbox.run, daemon=True, name="telegram-outbox").start()
        sinks.insert(0, telegram)
    else:
        describer = None  # current text-only destinations never receive descriptions
    watcher = Watcher(
        camera, detector, describer, FanoutNotifier(*sinks),
        check_interval=settings.check_interval, capture_seconds=settings.capture_seconds,
        frame_every=settings.frame_every, summary_interval=settings.summary_interval,
        data_dir=settings.data_dir, keep_alert_days=settings.keep_alert_days,
        on_loop=beat.touch, watch_schedule=settings.watch_schedule,
        alert_cooldown=settings.alert_cooldown, camera_name=settings.camera_name,
        verify_timeout=settings.verify_timeout)
    log.info("started: watching %s, every %ss, %d notification channel(s), description %s",
             "ON" if watcher.enabled else "OFF", watcher.check_interval, len(sinks),
             "on" if describer else "off")
    if telegram:
        bot = TelegramBot(api, members, watcher, telegram, on_poll=beat.touch, on_auth_error=beat.fail)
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
        return run_doctor(settings, camera_factory=build_camera, detector_factory=PersonDetector,
                          telegram_factory=TelegramAPI)
    try:
        if args.check_camera:
            return check_camera(build_camera(settings))
        parts = wire(settings)
    except CameraError as error:
        if not (args.once or args.check_camera):
            idle(str(error))
        log.error("%s", error)
        return 2
    if args.once:
        return test_once(settings, parts, args.describe)
    serve(settings, parts)


if __name__ == "__main__":
    raise SystemExit(main())
