"""Minimal Telegram Bot API client (stdlib only).

Errors never include the request URL, because it contains the bot token.
"""
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid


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
            try:
                desc = json.load(e).get("description", "")
            except Exception:  # noqa: BLE001
                desc = ""
            raise RuntimeError(f"telegram {method}: HTTP {e.code} {desc}") from None
        except urllib.error.URLError as e:
            raise RuntimeError(f"telegram {method}: {e.reason}") from None

    def send(self, chat, text, reply_to=None):
        return self.call("sendMessage", {"chat_id": chat, "text": text,
                                         "reply_to_message_id": reply_to})

    def photo(self, chat, jpeg, caption):
        return self.call("sendPhoto", {"chat_id": chat, "caption": caption[:1024]},
                         files={"photo": ("alert.jpg", jpeg, "image/jpeg")}, timeout=60)

    def updates(self, offset, timeout=50):
        """Long polling: waits up to `timeout` s for new messages."""
        return self.call("getUpdates", {"timeout": timeout, "offset": offset,
                                        "allowed_updates": json.dumps(["message"])},
                         timeout=timeout + 15)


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
