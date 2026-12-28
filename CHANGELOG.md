# Changelog

## Unreleased

Linux deployment, camera-source configuration and diagnostics.

`/interval` lets the admin change the seconds between checks from Telegram. The
value is kept across restarts; `/interval default` returns to `CHECK_INTERVAL`.

With `DESCRIBE=true`, the local model now verifies detections before an alert is
sent (`VERIFY_TIMEOUT`, 30 s) and stays loaded, using about 3 GB of memory all the
time. `MIN_CONF` now defaults to 0.6 instead of 0.5.
