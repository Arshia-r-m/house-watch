"""All settings, read once from environment variables (set in compose.yml and .env)."""
import json
import math
import os
from pathlib import Path


def _number(name, default, *, maximum=None, positive=False):
    """Parse a numeric setting without including the configured value in errors."""
    try:
        value = type(default)(os.environ.get(name, default))
    except ValueError:
        expected = "whole number" if isinstance(default, int) else "number"
        raise SystemExit(f"{name} must be a {expected}") from None
    if isinstance(value, float) and not math.isfinite(value):
        raise SystemExit(f"{name} must be finite")
    if positive and value <= 0:
        raise SystemExit(f"{name} must be greater than zero")
    if maximum is not None and not 0 <= value <= maximum:
        raise SystemExit(f"{name} must be between 0 and {maximum}")
    if value < 0:
        raise SystemExit(f"{name} must be nonnegative")
    return value


def _flag(name, default):
    """Parse a boolean setting; a blank value uses the default."""
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return default
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    raise SystemExit(f"{name} must be true or false")


# go2rtc (the camera)
GO2RTC_URL = os.environ.get("GO2RTC_URL", "http://go2rtc:1984")
GO2RTC_USER = os.environ.get("GO2RTC_USER", "")       # empty when go2rtc asks for no user
GO2RTC_PASSWORD = os.environ.get("GO2RTC_PASSWORD", "")
STREAM = os.environ.get("STREAM", "").strip()         # the go2rtc stream to look through

# local vision-language model (llama.cpp server)
LLM_URL = os.environ.get("LLM_URL", "http://llm:8080")
DESCRIBE = _flag("DESCRIBE", False)
# Disable thinking in the default Qwen model. Use {} for other model families.
try:
    LLM_EXTRA_BODY = json.loads(os.environ.get(
        "LLM_EXTRA_BODY", '{"chat_template_kwargs": {"enable_thinking": false}}'))
except ValueError:
    raise SystemExit("LLM_EXTRA_BODY must be a JSON object") from None
if not isinstance(LLM_EXTRA_BODY, dict):
    raise SystemExit("LLM_EXTRA_BODY must be a JSON object")

# person detector
MODEL_XML = os.environ.get("MODEL_XML", "/models/yolo26n_openvino_model/yolo26n.xml")
MIN_CONF = _number("MIN_CONF", 0.5, maximum=1)                   # person confidence
DETECTOR_THREADS = _number("DETECTOR_THREADS", 2, positive=True)  # CPU threads per detection

# schedule
CHECK_INTERVAL = _number("CHECK_INTERVAL", 300, positive=True)      # s between checks
CAPTURE_SECONDS = _number("CAPTURE_SECONDS", 20, positive=True)     # s of looking per check
FRAME_EVERY = _number("FRAME_EVERY", 2.0, positive=True)             # s between frames
SUMMARY_INTERVAL = _number("SUMMARY_INTERVAL", 3600, positive=True) # all-clear period
DARK_LEVEL = _number("DARK_LEVEL", 12.0, maximum=255)                # mean brightness 0-255

# storage
DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
KEEP_ALERT_DAYS = _number("KEEP_ALERT_DAYS", 30)

# Telegram
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
