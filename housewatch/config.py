"""All settings, in one place.

`load_settings()` builds a Settings object from environment variables (compose.yml
and .env). Each field reads the variable with the same name in upper case.
.env.example documents every variable with its default; tests/test_docs.py checks
that the two agree.
"""
import json
import math
import os
from dataclasses import MISSING, dataclass, field, fields
from pathlib import Path

from housewatch.core.schedule import parse_window
from housewatch.notify.text import validate_endpoint

# What Qwen3 models need to answer at once instead of thinking first.
DEFAULT_EXTRA_BODY = {"chat_template_kwargs": {"enable_thinking": False}}


@dataclass(frozen=True)
class Settings:
    """Everything the service can be told. Defaults are what runs with an empty .env."""

    # camera: go2rtc
    go2rtc_url: str = "http://go2rtc:1984"   # the go2rtc container, on its Docker network
    go2rtc_user: str = ""                    # empty when go2rtc asks for no user
    go2rtc_password: str = ""
    stream: str = ""                         # the go2rtc stream to look through (required)
    camera_source: str = ""                  # optional HTTP snapshot or file URI
    camera_name: str = ""                    # label for alerts from this instance
    dark_level: float = 12.0                 # mean brightness (0-255) below which a frame is skipped
    detect_stale_frames: bool = False         # flag exact repeats from live sources, not fixtures

    # person detector
    model_xml: str = "/models/yolo26n_openvino_model/yolo26n.xml"
    min_conf: float = 0.6                    # confidence needed to count as a person
    detector_threads: int = 2                # CPU threads per detection

    # description: a local vision-language model behind an OpenAI-style API
    llm_url: str = "http://llm:8080"
    describe: bool = False                   # opt in to verifying and describing detections
    verify_timeout: int = 30                 # s for all model calls of one check
    llm_extra_body: dict = field(default_factory=lambda: dict(DEFAULT_EXTRA_BODY))

    # schedule
    check_interval: int = 300                # s between checks
    capture_seconds: int = 20                # s of looking per check
    frame_every: float = 2.0                 # s between frames
    summary_interval: int = 3600             # s between "all clear" messages
    watch_schedule: str = ""                 # unrestricted unless HH:MM-HH:MM is set
    alert_cooldown: int = 0                  # minimum seconds between person broadcasts

    # storage
    data_dir: Path = Path("/data")
    keep_alert_days: int = 30

    # Telegram
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""               # the admin's chat; empty = setup mode
    telegram_photo_outbox: bool = False       # queue photos on disk for retry
    ntfy_url: str = ""
    ntfy_token: str = ""
    webhook_url: str = ""
    webhook_token: str = ""


class SettingsError(Exception):
    """A variable in .env cannot be read. The message names the variable and says what is wrong."""


_TRUE, _FALSE = ("1", "true", "yes", "on"), ("0", "false", "no", "off")


def _read(name, text, kind):
    """One value from the environment as `kind` (`text` is stripped, not empty)."""
    try:
        if kind is bool:
            if text.lower() in _TRUE:
                return True
            if text.lower() in _FALSE:
                return False
            raise ValueError
        if kind is dict:
            value = json.loads(text)
            if not isinstance(value, dict):
                raise ValueError
            return value
        return kind(text)   # int, float, str, Path
    except ValueError:
        want = {bool: "true or false", dict: "a JSON object", float: "a number",
                int: "a whole number", Path: "a path", str: "text"}[kind]
        raise SettingsError(f"{name} in .env must be {want}") from None


def load_settings(env=None):
    """Settings from `env` (a mapping of variables; default: the process environment).
    Raises SettingsError for a value that cannot be read. An unset or empty
    variable means the default; for text settings empty is a value of its own."""
    env = os.environ if env is None else env
    values = {}
    for f in fields(Settings):
        name, raw = f.name.upper(), env.get(f.name.upper())
        if raw is None or (not raw.strip() and f.type is not str):
            continue
        values[f.name] = _read(name, raw.strip(), f.type)
    settings = Settings(**values)
    if settings.alert_cooldown < 0:
        raise SettingsError("ALERT_COOLDOWN must be zero or a positive number of seconds")
    try:
        parse_window(settings.watch_schedule)
        for name, url, token in (("NTFY_URL", settings.ntfy_url, settings.ntfy_token),
                                 ("WEBHOOK_URL", settings.webhook_url, settings.webhook_token)):
            if url:
                validate_endpoint(url, token, name)
    except ValueError as error:
        raise SettingsError(str(error)) from None
    for name in ("check_interval", "capture_seconds", "frame_every", "summary_interval",
                 "detector_threads", "verify_timeout"):
        value = getattr(settings, name)
        if not math.isfinite(value) or value <= 0:
            raise SettingsError(f"{name.upper()} must be finite and greater than zero")
    for name, maximum in (("dark_level", 255), ("min_conf", 1)):
        if not 0 <= getattr(settings, name) <= maximum:
            raise SettingsError(f"{name.upper()} must be between 0 and {maximum}")
    if settings.keep_alert_days < 0:
        raise SettingsError("KEEP_ALERT_DAYS must be nonnegative")
    return settings


def defaults():
    """{VARIABLE_NAME: default} for every setting, as text, for documentation and tests."""
    out = {}
    for f in fields(Settings):
        value = f.default_factory() if f.default_factory is not MISSING else f.default
        if isinstance(value, dict):
            value = json.dumps(value, separators=(", ", ": "))
        elif isinstance(value, bool):
            value = str(value).lower()
        out[f.name.upper()] = str(value)
    return out
