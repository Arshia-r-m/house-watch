"""Minimal Telegram Bot API client (stdlib only).

Errors never include the request URL, because it contains the bot token.
"""
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid


class TelegramError(RuntimeError):
    """A Bot API call failed. `code` is the HTTP status (None for network errors);
    `retry_after` the seconds Telegram asked us to wait (None otherwise)."""

    def __init__(self, method, detail, code=None, retry_after=None):
        super().__init__(f"telegram {method}: {detail}")
        self.method, self.code, self.retry_after = method, code, retry_after


class TelegramAuthError(TelegramError):
    """HTTP 401: the token is not accepted. Nothing can be sent or received until it is replaced."""


class TelegramAPI:
    def __init__(self, token):
        self._base = f"https://api.telegram.org/bot{token}/"

    def call(self, method, params=None, files=None, timeout=30):
        params = {k: v for k, v in (params or {}).items() if v is not None}
        if files:
            data, ctype = _multipart(params, files)
        else:
            data, ctype = urllib.parse.urlencode(params).encode(), "application/x-www-form-urlencoded"
        req = urllib.request.Request(self._base + method, data=data,
                                     headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)["result"]
        except urllib.error.HTTPError as e:
            with e:
                try:
                    error = json.load(e)
                except (OSError, ValueError):
                    error = {}
            if not isinstance(error, dict):
                error = {}
            desc = error.get("description", "")
            if e.code == 401:
                raise TelegramAuthError(method, f"HTTP 401 {desc}", code=401) from None
            retry = (error.get("parameters") or {}).get("retry_after")
            raise TelegramError(method, f"HTTP {e.code} {desc}", code=e.code,
                                retry_after=retry) from None
        except urllib.error.URLError as e:
            raise TelegramError(method, str(e.reason)) from None
        except OSError:
            raise TelegramError(method, "connection interrupted or timed out") from None

    def get_me(self):
        """The bot's own account; also proves the token works."""
        return self.call("getMe")

    def send(self, chat, text, reply_to=None, buttons=None):
        """`buttons`: rows of (label, callback_data) shown under the message."""
        return self.call("sendMessage", {"chat_id": chat, "text": text,
                                         "reply_to_message_id": reply_to,
                                         "reply_markup": _keyboard(buttons)})

    def photo(self, chat, photo, caption):
        """`photo`: JPEG bytes (uploaded), or the file_id of a photo sent before."""
        params = {"chat_id": chat, "caption": caption[:1024]}
        if isinstance(photo, str):
            return self.call("sendPhoto", {**params, "photo": photo})
        return self.call("sendPhoto", params,
                         files={"photo": ("alert.jpg", photo, "image/jpeg")}, timeout=60)

    def video(self, chat, mp4, caption):
        """Upload an MP4 as a playable video (bots may upload up to 50 MB)."""
        return self.call("sendVideo", {"chat_id": chat, "caption": caption[:1024],
                                       "supports_streaming": "true"},
                         files={"video": ("check.mp4", mp4, "video/mp4")}, timeout=180)

    def document(self, chat, data, filename, mime, caption):
        """Upload any file as a download (fallback when sendVideo refuses a clip)."""
        return self.call("sendDocument", {"chat_id": chat, "caption": caption[:1024]},
                         files={"document": (filename, data, mime)}, timeout=180)

    def edit(self, chat, message_id, text):
        """Replace a message's text and remove its buttons."""
        return self.call("editMessageText", {"chat_id": chat, "message_id": message_id,
                                             "text": text})

    def answer_button(self, callback_id, text=None):
        """Acknowledge a button tap (stops the spinner; `text` shows as a toast)."""
        return self.call("answerCallbackQuery", {"callback_query_id": callback_id,
                                                 "text": text})

    def set_commands(self, commands, chat=None):
        """The "/" menu: [(command, description)], for everyone or one chat."""
        scope = {"type": "chat", "chat_id": chat} if chat else {"type": "default"}
        return self.call("setMyCommands", {
            "commands": json.dumps([{"command": c, "description": d} for c, d in commands]),
            "scope": json.dumps(scope)})

    def updates(self, offset, timeout=50):
        """Long polling: waits up to `timeout` s for new messages and button taps."""
        return self.call("getUpdates", {"timeout": timeout, "offset": offset,
                                        "allowed_updates": json.dumps(["message",
                                                                       "callback_query"])},
                         timeout=timeout + 15)


def _keyboard(buttons):
    if not buttons:
        return None
    return json.dumps({"inline_keyboard": [[{"text": label, "callback_data": data}
                                            for label, data in row] for row in buttons]})


def _multipart(params, files):
    boundary = uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"'
             f"\r\n\r\n{v}\r\n".encode() for k, v in params.items()]
    for k, (name, blob, ctype) in files.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; '
                     f'filename="{name}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()
                     + blob + b"\r\n")
    return (b"".join(parts) + f"--{boundary}--\r\n".encode(),
            f"multipart/form-data; boundary={boundary}")
