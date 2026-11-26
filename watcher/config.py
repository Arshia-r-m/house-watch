"""All settings, read once from environment variables (set in compose.yml and .env)."""
import json
import os
from pathlib import Path

DEFAULT_EXTRA_BODY = '{"chat_template_kwargs": {"enable_thinking": false}}'


def _flag(name, default):
    """A true/false setting: accepts 1/true/yes/on and 0/false/no/off."""
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    if value.strip().lower() in ("1", "true", "yes", "on"):
        return True
    if value.strip().lower() in ("0", "false", "no", "off"):
        return False
    raise SystemExit(f"{name}={value!r} in .env is neither true nor false")


# go2rtc (the camera)
GO2RTC_URL = os.environ.get("GO2RTC_URL", "http://go2rtc:1984")
GO2RTC_USER = os.environ.get("GO2RTC_USER", "")       # empty when go2rtc asks for no user
GO2RTC_PASSWORD = os.environ.get("GO2RTC_PASSWORD", "")
STREAM = os.environ.get("STREAM", "")                 # the go2rtc stream to look through

# local vision-language model (llama.cpp server)
LLM_URL = os.environ.get("LLM_URL", "http://llm:8080")
DESCRIBE = _flag("DESCRIBE", True)   # describe the person in alert photos (needs the llm service)
try:   # model-specific request fields; the default suits Qwen3 models (answer at once, no thinking)
    LLM_EXTRA_BODY = json.loads(os.environ.get("LLM_EXTRA_BODY", DEFAULT_EXTRA_BODY))
except ValueError as e:
    raise SystemExit(f"LLM_EXTRA_BODY in .env is not valid JSON: {e}") from None

# person detector
MODEL_XML = os.environ.get("MODEL_XML", "/models/yolo26n_openvino_model/yolo26n.xml")
MIN_CONF = float(os.environ.get("MIN_CONF", "0.5"))                # person confidence
DETECTOR_THREADS = int(os.environ.get("DETECTOR_THREADS", "2"))    # CPU threads per detection

# schedule
CHECK_INTERVAL = int(os.environ.get("CHECK_INTERVAL", "300"))      # s between checks
CAPTURE_SECONDS = int(os.environ.get("CAPTURE_SECONDS", "20"))     # s of looking per check
FRAME_EVERY = float(os.environ.get("FRAME_EVERY", "2"))            # s between frames
SUMMARY_INTERVAL = int(os.environ.get("SUMMARY_INTERVAL", "3600")) # all-clear period
DARK_LEVEL = float(os.environ.get("DARK_LEVEL", "12"))             # mean brightness 0-255

# storage
DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
KEEP_ALERT_DAYS = int(os.environ.get("KEEP_ALERT_DAYS", "30"))

# Telegram
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
