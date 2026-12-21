<div align="center">

# House Watch

**Turn a spare Linux laptop into a camera that tells you when it sees a person.**

[![CI](https://github.com/Arshia-r-m/house-watch/actions/workflows/ci.yml/badge.svg)](https://github.com/Arshia-r-m/house-watch/actions/workflows/ci.yml)
[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.13-blue.svg)](Dockerfile)
[![Linux](https://img.shields.io/badge/linux-amd64%20%7C%20arm64-lightgrey.svg)](#requirements)


[Quick start](#quick-start) · [Cameras](#cameras) · [Alerts and commands](#alerts-and-commands) · [Privacy](#privacy) · [Settings](#settings) · [Development](#development)

</div>

---

House Watch looks through a camera for a few seconds every few minutes, finds
people **on your own machine**, and sends you a Telegram message with the
photo. Nothing is recorded continuously and no image leaves your home unless
an alert is sent.

```text
            ┌──────────────────── your laptop ────────────────────┐
 webcam ──▶ │ go2rtc ──▶ watcher ──▶ person detector (OpenVINO)    │
            │               │                                     │
            │               └─▶ description model (optional)        │
            └───────────────┬──────────────────────────────────────┘
                            │ only when somebody is detected
                            ▼
                      Telegram  ──▶  your phone and approved members
```

**What it is good for:** knowing when someone is in view while you are away,
with a photo and a plain-language description.

**What it is not:** a security system. It samples about 20 seconds out of
every 5 minutes, it cannot see in the dark, and it stops when the laptop
sleeps. Do not rely on it as the only protection of anything.

## Requirements

| | |
|---|---|
| Computer | A Linux machine that stays on, with Docker. Runs on amd64; arm64 is built and tested in CI, not yet on real hardware. |
| Software | Docker with Compose **2.24+**, `curl`, `sha256sum`, Python 3. |
| Memory | Detection only fits small machines (the watcher is capped at 768 MB). 8 GB recommended with descriptions. |
| Camera | A built-in or USB webcam, a go2rtc stream, or a camera with a snapshot URL. |
| Telegram | A bot token from [@BotFather](https://t.me/BotFather). Free. |

Windows and macOS hosts have not been tested.

## Quick start

The steps below use the laptop's own webcam. Other cameras are described under
[Cameras](#cameras).

1. **Prepare the project.** Nothing is started yet, and the camera stays off.

   ```sh
   git clone https://github.com/Arshia-r-m/house-watch.git
   cd house-watch
   sh scripts/install.sh
   ```

2. **Add the person detector.** Follow [deploy/models.md](deploy/models.md) to
   download and export it into `models/`.

3. **Point at your webcam.**

   ```sh
   sh scripts/webcams.sh
   ```

   Copy the two printed lines into `.env`, then set the rest in the same file:

   ```ini
   COMPOSE_PROFILES=go2rtc
   STREAM=webcam
   GO2RTC_USER=housewatch          # any name
   GO2RTC_PASSWORD=<a long random password>
   TELEGRAM_BOT_TOKEN=<from @BotFather>
   ```

   Leave `TELEGRAM_CHAT_ID` empty for now.

4. **Check everything, then start.**

   ```sh
   docker compose up -d go2rtc
   docker compose run --rm watcher python -m housewatch --doctor
   docker compose up -d watcher
   ```

   The doctor checks storage, the detector, the camera and Telegram one by one
   and sends nothing. Fix anything it reports before the last line.

5. **Make yourself the admin.** Send `/start` to your bot in a private chat. It
   replies with a chat id. Put it in `.env` as `TELEGRAM_CHAT_ID=...` and run
   `docker compose up -d watcher` once more.

Send `/status` to confirm it is watching, and `/check` to get a photo and a
short clip right away.

Useful afterwards: `docker compose logs -f watcher` to follow what it does,
`docker compose stop` to stop it. Keep the laptop from suspending, or it
cannot watch.

## Cameras

| You have | What to do |
|---|---|
| **A webcam on this computer** | The quick start above. |
| **An IP camera (RTSP/ONVIF)** | Add it to [go2rtc](https://github.com/AlexxIT/go2rtc) yourself, then point House Watch at that stream. |
| **go2rtc already running** | Set `GO2RTC_URL`, `STREAM` and the credentials. If it runs in another Docker network, add the flags shown below. |
| **A camera with a snapshot URL** | Set `CAMERA_SOURCE=https://user:pass@camera/snap.jpg`. Snapshots only: `/check` has no clip. |
| **No camera, just trying it** | Put a JPEG in `data/demo.jpg` and set `CAMERA_SOURCE=file:///data/demo.jpg`. |

When go2rtc is not one of this project's containers:

```sh
docker compose -f compose.yml -f compose.external-go2rtc.yml up -d watcher
```

Set `GO2RTC_NETWORK` if its network is not called `go2rtc_default`, and reuse
the same two `-f` flags for every later `docker compose` command.

### More than one camera

Run one project per camera, each with its own settings, data and Telegram bot:

```sh
cp .env front.env          # then edit the camera lines and CAMERA_NAME in front.env
mkdir data/front
docker compose --env-file front.env -p house-watch-front up -d
```

Set `WATCHER_ENV_FILE=front.env`, `WATCHER_DATA_PATH=./data/front` and
`CAMERA_NAME=Front door` inside `front.env`, and give it its own camera
source and bot token. Each camera is a separate bot; they do not share one
chat.

## Alerts and commands

When somebody is detected, the admin and every approved member get the photo
with the time and confidence. With descriptions switched on, a second message
describes what the person looks like and is doing.

| Command | Who | Effect |
|---|---|---|
| `/on`, `/off` | admin, members | Start or stop the scheduled checks, for everyone. |
| `/check` | admin, members | Look right now and reply with the result and a 20 s clip. |
| `/status` | admin, members | Whether it is watching, the last check, the counters. |
| `/members` | admin | Approve join requests, remove members, unblock people. |
| `/interval` | admin | Show or change the seconds between checks, for example `/interval 30`. The value survives a restart; `/interval default` returns to `CHECK_INTERVAL`. |

Housemates open a private chat with the bot and press Start; you get an
**Approve** button. Messages in group chats are ignored.

Instead of Telegram, or next to it, House Watch can send plain-text events to
an [ntfy](https://ntfy.sh) topic or a webhook of your own. Those carry text
only, never photos, and do not accept commands.

### Optional: verification and descriptions

A small vision model can run on the same laptop in a second container. It looks
at each detection before you are alerted: when it sees no person in up to three
frames, no alert is sent. Otherwise it describes the person. If it fails or
takes longer than `VERIFY_TIMEOUT`, you still get the alert, marked UNVERIFIED.

It costs 1.9 GB of download and about 3 GB of memory, all the time. A
2-billion-parameter model can be wrong: it may describe details badly, or
reject a real person. Rejected photos stay in `data/alerts/` as
`rejected-*.jpg`, and `/status` counts them.

```sh
sh scripts/download-models.sh --with-llm
```

Then set `COMPOSE_PROFILES=go2rtc,llm` and `DESCRIBE=true` in `.env` and run
`docker compose up -d`.

## Privacy

House Watch runs in your home and has no account, no cloud service and no
analytics. This is the whole list of what happens to your data.

| Data | Where it goes | Kept |
|---|---|---|
| Camera frames | Processed on your machine and discarded. | Not stored. |
| Alert photo | Sent to Telegram for the admin and approved members. | `data/alerts/` for 30 days, on your disk. |
| Rejected detection | Not sent. | `data/alerts/rejected-*.jpg` for 30 days, on your disk. |
| Description | Written by the local model, sent to Telegram. | Only in the container log. |
| `/check` clip | Sent to the person who asked. | Not stored. |
| Bot token, camera password | Read from `.env`, used to reach Telegram and the camera. | Only in `.env`. |
| Member names and chat ids | Pulled from Telegram when they write to the bot. | `data/members.json`. |

Things worth knowing:

- **Telegram is a third party.** Photos you send are subject to Telegram's
  privacy policy, not this project's. If that matters, use text-only
  notifications, which never include images.
- **Nothing else leaves the machine.** The only connections are to Telegram or
  to the notification address you configure. The detector library (OpenVINO)
  ships a usage-statistics helper, but House Watch never enables it.
- **Approved members see every alert photo** and can switch watching off.
  Approve people with that in mind.
- **Pending photos** can be kept for retry: with `TELEGRAM_PHOTO_OUTBOX=true`
  they wait up to one hour in `data/telegram-outbox.db`. Descriptions and
  clips are never queued.
- Deleting photos on your disk does not delete copies already in Telegram.

Only point it at places where you are allowed to record, and tell the people
who live or work there. Back up or delete the `data/` folder as you see fit;
House Watch never reads it for any other purpose.

## Settings

Every setting is listed and explained in [`.env.example`](.env.example). The
ones you are most likely to change:

| Setting | Default | Meaning |
|---|---|---|
| `CHECK_INTERVAL`, `CAPTURE_SECONDS` | `300`, `20` | Look 20 s every 5 minutes. The admin can change the first from Telegram with `/interval`. |
| `WATCH_SCHEDULE` | off | Only watch between two times, for example `20:00-06:00`. |
| `ALERT_COOLDOWN` | `0` | Minimum seconds between two person alerts. |
| `MIN_CONF` | `0.6` | How sure the detector must be. Higher means fewer false alarms and more misses. |
| `KEEP_ALERT_DAYS` | `30` | Days to keep alert photos. |
| `TZ` | `UTC` | Time zone for the times in messages. |
| `PUID`, `PGID` | `1000`, `1000` | The user the containers run as. Must own `data/`. |

## Development

The unit tests need no camera, token or model files:

```sh
python -m pip install numpy pillow
python -m unittest discover -s tests
```

The same suite runs in CI inside the real image, on amd64 and arm64. See
[CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request, and
[SECURITY.md](SECURITY.md) to report a problem privately.

## License

GNU Affero General Public License, version 3 only. See [LICENSE](LICENSE).
The detector and description models keep their own licenses, listed in
[THIRD_PARTY.md](THIRD_PARTY.md).
