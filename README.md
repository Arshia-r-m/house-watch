# House Watch

Turn a Linux laptop into an on-demand camera monitor. House Watch samples a
camera, detects people locally with OpenVINO, and sends Telegram alerts. An
optional local vision model adds a short description to the alert.

**This is not continuous recording or a replacement for a security system.**
By default it samples every two seconds for about 20 seconds between
five-minute waits. It can miss activity outside those windows, in the dark,
or when the laptop suspends.

## Quick start: Linux + built-in or USB webcam

Use Docker with Compose **2.24+**, `curl`, `sha256sum`, and Python 3. The current runtime
has been tested on Linux x86-64; arm64 and Docker Desktop are not yet verified.

1. Clone this repository and run `sh scripts/install.sh` from the project
   folder. This creates `.env` and `data/`, downloads the detector checkpoint,
   and builds the watcher. It does **not** start the camera.
2. [Export the detector](deploy/models.md) into `models/`. Note the upstream
   model licensing described there.
3. Run `sh scripts/webcams.sh`. Copy the capture node's `CAMERA_DEVICE` and
   `CAMERA_GID` into `.env`. Set `COMPOSE_PROFILES=go2rtc`, `STREAM=webcam`,
   and choose a `GO2RTC_USER` and a strong `GO2RTC_PASSWORD`. The bundled API
   has no published host port. If your webcam does not support the example's
   720p MJPEG mode, adjust the stream in `deploy/go2rtc.yaml`.
4. In Telegram, create a bot with `@BotFather`. Set `TELEGRAM_BOT_TOKEN` in
   `.env`; leave `TELEGRAM_CHAT_ID` empty.
5. Start the camera service and check the installation:

   ```sh
   docker compose up -d go2rtc
   docker compose run --rm watcher python -m housewatch --doctor
   docker compose up -d watcher
   ```

6. Open a private chat with the bot and send `/start`. Copy the returned ID
   into `TELEGRAM_CHAT_ID`, then run `docker compose up -d watcher` again to
   recreate the container with the new setting. Monitoring is on by default
   unless the persisted state says otherwise. Use `/status` to verify and
   `/check` for a manual check and clip.

See [`.env.example`](.env.example) for settings. Use `docker compose logs -f
watcher` for troubleshooting; `docker compose stop` stops the running
services. Keep the laptop awake when you expect it to monitor.

### Existing go2rtc

Set `GO2RTC_URL`, `STREAM`, and credentials as needed. The watcher needs
`/api/frame.jpeg` and, for manual clips, `/api/stream.mp4`. If the server is
on another Docker network, run Compose with:

```sh
docker compose -f compose.yml -f compose.external-go2rtc.yml up -d watcher
```

Set `GO2RTC_NETWORK` if its name is not `go2rtc_default`. Reuse the same
`-f` flags for commands such as `logs` and `run --rm watcher … --doctor`.

For a network snapshot endpoint, set `CAMERA_SOURCE` to its HTTP(S) JPEG or
PNG URL. For a local demo, place an image at `data/demo.jpg` and set
`CAMERA_SOURCE=file:///data/demo.jpg`. Both bypass go2rtc and only support
snapshots, not `/check` clips. For RTSP, configure a named source in your
go2rtc deployment, then point the watcher at that stream.

### More than one camera

Run one Compose project per camera. Copy `.env` to a new private file such
as `front.env`, set `WATCHER_ENV_FILE=front.env`,
`WATCHER_DATA_PATH=./data/front`, and `CAMERA_NAME=Front door` in that file,
then set its source and notification credentials. Create `data/front` as
your normal user, and run:

```sh
docker compose --env-file front.env -p house-watch-front up -d
```

Repeat for each camera with a distinct project, data directory, and Telegram
bot token (two processes cannot reliably poll the same bot). Use the same
options for `logs`, `stop`, and `run`. Keep the instance env files private.
These are independent watchers, not a unified multi-camera bot.

### Optional descriptions

Run `sh scripts/download-models.sh --with-llm`. Set `DESCRIBE=true` and add
`llm` to `COMPOSE_PROFILES` (`go2rtc,llm` for the bundled webcam). Run `docker
compose up -d`, then run the doctor again. The model files take about 1.9 GB
of disk space; an 8 GB laptop is recommended for this mode.

## Privacy and controls

Detection is local. **Telegram alerts are not local:** alert photos and
descriptions go to the admin and approved members; requested clips go to
the requester. Approved members can also change the shared on/off state.
`/off` stops scheduled checks; it does not prevent a manual `/check`. Alert
photos are also stored in `data/alerts` (30 days by default). Local pruning
does not remove copies already sent to Telegram. Keep `.env`, configuration
containing credentials, and `data/` private. Use the camera only where you
have permission to record, and do not expose the go2rtc API publicly.

If `TELEGRAM_PHOTO_OUTBOX=true`, pending person-alert photos are also stored
in `data/telegram-outbox.db` and retried for up to one hour while the service
is running. Descriptions and clips are not queued. A timed-out delivery may
be duplicated if Telegram accepted it before the connection dropped. If
disabling this option permanently, stop the watcher and remove that database
yourself if you want to delete its pending photos.

### Text-only notifications

Set `NTFY_URL` to a private ntfy topic URL or `WEBHOOK_URL` to a trusted
endpoint accepting `POST` requests with `{"event": "...", "message": "..."}`
JSON. Optional `NTFY_TOKEN` and `WEBHOOK_TOKEN` send a bearer token over HTTPS.
These channels receive event text but not photos, descriptions, or clips.
If you leave the Telegram token empty and use only text channels, Telegram
commands aren't available. Use `docker compose stop watcher` to pause.

## Development

From the project root, install numpy and Pillow into a Python environment
and run `python -m unittest discover -s tests`. The unit suite uses fakes
and needs no camera, bot token, or model files.

## License

The House Watch source is licensed under the [GNU Affero General Public
License, version 3 only](LICENSE). See [third-party terms](THIRD_PARTY.md)
for the separately licensed models and dependencies.
