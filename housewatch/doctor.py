"""Installation checks. Never prints credentials or saves captured media."""
import tempfile
import urllib.request

from housewatch.camera.camera import CameraError
from housewatch.notify.telegram import TelegramAuthError


def run_doctor(settings, *, camera_factory, detector_factory, telegram_factory):
    failures = 0

    def check(name, probe):
        nonlocal failures
        try:
            detail = probe()
        except (CameraError, CheckFailed) as error:
            failures += 1
            print(f"FAIL {name}: {error}")
        except Exception as error:
            failures += 1
            print(f"FAIL {name}: {type(error).__name__}; check configuration and connectivity")
        else:
            print(f"OK   {name}: {detail}")

    def storage():
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=settings.data_dir) as handle:
            handle.write(b"housewatch doctor")
            handle.flush()
        return "data directory is writable"

    def detector():
        detector_factory(settings.model_xml, settings.min_conf, settings.detector_threads)
        return "OpenVINO compiled the configured detector"

    def camera():
        source = camera_factory(settings)
        img = source.grab()
        return f"received a {img.width}×{img.height} frame"

    def telegram():
        if not settings.telegram_bot_token:
            raise CheckFailed("set TELEGRAM_BOT_TOKEN in .env")
        try:
            telegram_factory(settings.telegram_bot_token).get_me()
        except TelegramAuthError:
            raise CheckFailed("Telegram rejected TELEGRAM_BOT_TOKEN") from None
        return "bot token accepted"

    def llm():
        with urllib.request.urlopen(settings.llm_url.rstrip("/") + "/health", timeout=10) as response:
            if response.status != 200:
                raise CheckFailed("model server is not ready")
        return "model server is ready"

    check("storage", storage)
    check("detector", detector)
    check("camera", camera)
    if settings.telegram_bot_token or not (settings.ntfy_url or settings.webhook_url):
        check("Telegram", telegram)
    else:
        print("SKIP Telegram: a text notification channel is configured")
    if settings.ntfy_url or settings.webhook_url:
        print("SKIP text delivery: doctor never sends notifications")
    if settings.describe and (settings.telegram_bot_token or not (settings.ntfy_url or settings.webhook_url)):
        check("description model", llm)
    else:
        reason = "DESCRIBE=false" if not settings.describe else "text-only notifications"
        print(f"SKIP description model: {reason}")
    return int(failures != 0)


class CheckFailed(RuntimeError):
    """A diagnostic error whose text is safe to print."""
