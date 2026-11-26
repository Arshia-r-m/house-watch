"""Daily monitoring window in the watcher's local time zone."""
import re
from datetime import datetime


def parse_window(value):
    if not value:
        return None
    match = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)", value)
    if not match:
        raise ValueError("WATCH_SCHEDULE must be HH:MM-HH:MM, or empty for no restriction")
    begin_h, begin_m, end_h, end_m = map(int, match.groups())
    begin, end = begin_h * 60 + begin_m, end_h * 60 + end_m
    if begin == end:
        raise ValueError("WATCH_SCHEDULE start and end must differ")
    return begin, end


def in_window(window, now=None):
    if window is None:
        return True
    now = datetime.now() if now is None else now
    minute = now.hour * 60 + now.minute
    begin, end = window
    return begin <= minute < end if begin < end else minute >= begin or minute < end
