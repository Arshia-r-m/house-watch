"""Tests for the request the describer sends to the model server (no model, no network)."""
import io
import json
import unittest
from unittest import mock

from housewatch.describe import Describer
from housewatch.describe.describer import _detection_crop
from PIL import Image

EMPTY = Image.new("RGB", (64, 48), (128, 128, 128))
ANSWER = json.dumps({"choices": [{"message": {"content": json.dumps(
    {"person_present": True, "description": "  A man by the door.  "})}}]}).encode()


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
    def send(self, payload=ANSWER, **kwargs):
        sent = {}

        def fake_urlopen(req, timeout=None):
            sent["url"], sent["body"], sent["timeout"] = req.full_url, json.loads(req.data), timeout
            return _Response(payload)

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            text = Describer("http://llm:8080", **kwargs).describe(EMPTY)
        return text, sent

    def test_sends_the_photo_and_the_prompt_and_returns_the_answer(self):
        text, sent = self.send(extra_body={"chat_template_kwargs": {"enable_thinking": False}})
        self.assertEqual(text.text, "A man by the door.")
        self.assertEqual(sent["url"], "http://llm:8080/v1/chat/completions")
        content = sent["body"]["messages"][0]["content"]
        self.assertTrue(content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertIn("Do not guess who they are", content[1]["text"])
        self.assertEqual(sent["body"]["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(sent["body"]["max_tokens"], 400)

    def test_without_extra_body_the_request_is_plain(self):
        _, sent = self.send()
        self.assertNotIn("chat_template_kwargs", sent["body"])

    def test_extra_body_can_override_a_default_field(self):
        _, sent = self.send(extra_body={"max_tokens": 50})
        self.assertEqual(sent["body"]["max_tokens"], 50)

    @staticmethod
    def response(result):
        content = result if isinstance(result, str) else json.dumps(result)
        body = {"choices": [{"message": {"content": content}}]}
        return io.BytesIO(json.dumps(body).encode())

    def test_structured_verdict_and_detection_crop(self):
        result = {"person_present": False, "description": " Only a chair is visible. "}
        with mock.patch("urllib.request.urlopen",
                   return_value=self.response(result)) as urlopen:
            description = Describer("http://llm:8080").describe(EMPTY, [(1, 1, 20, 40)])
        self.assertFalse(description.person_present)
        self.assertEqual(description.text, "Only a chair is visible.")
        body = json.loads(urlopen.call_args.args[0].data)
        content = body["messages"][0]["content"]
        self.assertEqual([part["type"] for part in content], ["image_url", "image_url", "text"])
        self.assertEqual(body["response_format"], {"type": "json_object"})

    def test_fenced_json_is_accepted(self):
        result = {"person_present": True, "description": "One person."}
        fenced = f"```json\n{json.dumps(result)}\n```"
        with mock.patch("urllib.request.urlopen", return_value=self.response(fenced)):
            description = Describer("http://llm:8080").describe(EMPTY)
        self.assertTrue(description.person_present)

    def test_detection_crop_handles_multiple_and_unusable_boxes(self):
        self.assertIsNone(_detection_crop(EMPTY, None))
        self.assertIsNone(_detection_crop(EMPTY, [(1, 1, 1, 20)]))
        self.assertIsNone(_detection_crop(EMPTY, [(-20, -20, -10, -10)]))
        crop = _detection_crop(EMPTY, [(1, 1, 20, 40), (30, 5, 50, 45)])
        self.assertEqual(crop.size, (62, 48))

    def test_non_json_http_response_is_an_error(self):
        with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(b"not JSON")):
            with self.assertRaises(json.JSONDecodeError):
                Describer("http://llm:8080").describe(EMPTY)

    def test_invalid_structured_response_is_an_error(self):
        invalid = [
            "not JSON",
            {"person_present": "no", "description": "Only a chair."},
            {"person_present": True, "description": ""},
        ]
        for result in invalid:
            with self.subTest(result=result):
                with mock.patch("urllib.request.urlopen",
                           return_value=self.response(result)):
                    with self.assertRaises(ValueError):
                        Describer("http://llm:8080").describe(EMPTY)


if __name__ == "__main__":
    unittest.main()
