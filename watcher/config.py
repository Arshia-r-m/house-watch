"""All settings, read once from environment variables (set in compose.yml and .env)."""
import os
from pathlib import Path

# go2rtc (the camera)
GO2RTC_URL = os.environ.get("GO2RTC_URL", "http://go2rtc:1984")
GO2RTC_USER = os.environ.get("GO2RTC_USER", "")       # empty when go2rtc asks for no user
GO2RTC_PASSWORD = os.environ.get("GO2RTC_PASSWORD", "")
STREAM = os.environ.get("STREAM", "")                 # the go2rtc stream to look through

# local vision-language model (llama.cpp server)
LLM_URL = os.environ.get("LLM_URL", "http://llm:8080")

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
