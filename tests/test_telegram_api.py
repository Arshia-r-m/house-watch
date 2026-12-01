"""Tests for the Telegram client against a tiny local HTTP server.

The server stands in for api.telegram.org, so these check the real request and
response handling (status codes, error bodies, what ends up in error messages).
"""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from housewatch.notify.telegram import TelegramAPI, TelegramAuthError, TelegramError

TOKEN = "123456789:AAFake-token-that-must-never-show-up-in-an-error"


class FakeTelegram:
    """Answers every POST with the status and body it was last told to use."""

    def __init__(self):
        self.status, self.body, self.requests = 200, "{}", []
        handler = self._handler()
        self.server = HTTPServer(("127.0.0.1", 0), handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _handler(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                outer.requests.append((self.path, self.headers.get("Content-Type"),
                                       self.rfile.read(length)))
                payload = json.dumps(outer.body).encode()
                self.send_response(outer.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        return Handler

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class TelegramAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FakeTelegram()

    @classmethod
    def tearDownClass(cls):
        cls.server.close()

    def setUp(self):
        self.api = TelegramAPI(TOKEN)
        self.api._base = f"http://127.0.0.1:{self.server.port}/bot{TOKEN}/"   # the real URL shape

    def test_ok_returns_the_result_field(self):
        self.server.status, self.server.body = 200, {"ok": True, "result": {"username": "a_bot"}}
        self.assertEqual(self.api.get_me(), {"username": "a_bot"})
        self.assertTrue(self.server.requests[-1][0].endswith("/getMe"))

    def test_401_is_an_auth_error_and_names_no_token(self):
        self.server.status, self.server.body = 401, {"ok": False, "description": "Unauthorized"}
        with self.assertRaises(TelegramAuthError) as caught:
            self.api.get_me()
        self.assertIn("HTTP 401 Unauthorized", str(caught.exception))
        self.assertNotIn(TOKEN, str(caught.exception))
        self.assertEqual(caught.exception.method, "getMe")

    def test_429_carries_the_wait_time(self):
        self.server.status = 429
        self.server.body = {"ok": False, "description": "Too Many Requests: retry after 7",
                            "parameters": {"retry_after": 7}}
        with self.assertRaises(TelegramError) as caught:
            self.api.send("1", "hi")
        self.assertEqual(caught.exception.retry_after, 7)
        self.assertEqual(caught.exception.code, 429)

    def test_other_errors_keep_the_status_and_description(self):
        self.server.status, self.server.body = 400, {"ok": False, "description": "chat not found"}
        with self.assertRaises(TelegramError) as caught:
            self.api.send("1", "hi")
        self.assertEqual(str(caught.exception), "telegram sendMessage: HTTP 400 chat not found")
        self.assertIsNone(caught.exception.retry_after)

    def test_unreachable_server_is_a_plain_error_without_the_token(self):
        self.api._base = "http://127.0.0.1:9/"   # nothing listens on port 9 here
        with self.assertRaises(TelegramError) as caught:
            self.api.get_me()
        self.assertNotIsInstance(caught.exception, TelegramAuthError)
        self.assertNotIn(TOKEN, str(caught.exception))

    def test_the_token_is_only_ever_in_the_url(self):
        self.server.status, self.server.body = 200, {"ok": True, "result": 5}
        self.api.send("42", "hello")
        path, ctype, data = self.server.requests[-1]
        self.assertTrue(path.startswith("/bot" + TOKEN + "/sendMessage"))
        self.assertEqual(ctype, "application/x-www-form-urlencoded")
        self.assertIn(b"chat_id=42", data)
        self.assertIn(b"text=hello", data)
        self.assertNotIn(TOKEN.encode(), data)


if __name__ == "__main__":
    unittest.main()
