"""Tests for the request the describer sends to the model server (no model, no network)."""
import json
import unittest
from unittest import mock

from housewatch.describe import Describer
from PIL import Image

EMPTY = Image.new("RGB", (64, 48), (128, 128, 128))


class _Response:
    """What urllib gives back for one request."""

    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._payload


class DescriberTests(unittest.TestCase):
    def send(self, payload=b'{"choices":[{"message":{"content":"  A man by the door.  "}}]}', **kwargs):
        sent = {}

        def fake_urlopen(req, timeout=None):
            sent["url"], sent["body"], sent["timeout"] = req.full_url, json.loads(req.data), timeout
            return _Response(payload)

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            text = Describer("http://llm:8080", **kwargs).describe(EMPTY)
        return text, sent

    def test_sends_the_photo_and_the_prompt_and_returns_the_answer(self):
        text, sent = self.send(extra_body={"chat_template_kwargs": {"enable_thinking": False}})
        self.assertEqual(text, "A man by the door.")
        self.assertEqual(sent["url"], "http://llm:8080/v1/chat/completions")
        content = sent["body"]["messages"][0]["content"]
        self.assertTrue(content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertIn("Do not guess who they are", content[1]["text"])
        self.assertEqual(sent["body"]["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(sent["body"]["max_tokens"], 200)

    def test_without_extra_body_the_request_is_plain(self):
        _, sent = self.send()
        self.assertNotIn("chat_template_kwargs", sent["body"])

    def test_extra_body_can_override_a_default_field(self):
        _, sent = self.send(extra_body={"max_tokens": 50})
        self.assertEqual(sent["body"]["max_tokens"], 50)


if __name__ == "__main__":
    unittest.main()
