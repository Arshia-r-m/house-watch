"""Tests for reading the settings from the environment."""
import unittest
from pathlib import Path

from housewatch.config import Settings, SettingsError, defaults, load_settings


class LoadSettingsTests(unittest.TestCase):
    def test_nothing_set_gives_the_defaults(self):
        self.assertEqual(load_settings({}), Settings())

    def test_values_are_read_with_their_type(self):
        s = load_settings({"CHECK_INTERVAL": "600", "MIN_CONF": "0.6", "DESCRIBE": "no",
                           "DATA_DIR": "/tmp/x", "LLM_EXTRA_BODY": '{"a": 1}',
                           "TELEGRAM_BOT_TOKEN": " 12:ab ", "STREAM": "door"})
        self.assertEqual((s.check_interval, s.min_conf, s.describe), (600, 0.6, False))
        self.assertEqual(s.data_dir, Path("/tmp/x"))
        self.assertEqual(s.llm_extra_body, {"a": 1})
        self.assertEqual(s.telegram_bot_token, "12:ab")   # spaces around a value never count
        self.assertEqual(s.stream, "door")

    def test_yes_and_no_spellings(self):
        for text, value in [("1", True), ("TRUE", True), ("on", True), ("yes", True),
                            ("0", False), ("off", False), ("No", False)]:
            with self.subTest(text=text):
                self.assertEqual(load_settings({"DESCRIBE": text}).describe, value)

    def test_empty_means_default(self):
        self.assertEqual(load_settings({"CHECK_INTERVAL": " ", "DESCRIBE": ""}), Settings())

    def test_a_setting_survives_only_as_itself(self):
        """A Settings object cannot be changed behind the back of the service."""
        s = load_settings({"STREAM": "door"})
        with self.assertRaises(Exception):
            s.stream = "other"

    def test_unknown_variables_are_ignored(self):
        self.assertEqual(load_settings({"NOT_A_SETTING": "1"}), Settings())

    def test_bad_values_name_the_variable_and_say_what_is_wrong(self):
        for name, value, hint in [("CHECK_INTERVAL", "5 min", "whole number"),
                                  ("MIN_CONF", "high", "a number"),
                                  ("DETECTOR_THREADS", "2.5", "whole number"),
                                  ("DESCRIBE", "maybe", "true or false"),
                                  ("LLM_EXTRA_BODY", "[1]", "a JSON object"),
                                  ("LLM_EXTRA_BODY", "{oops", "a JSON object")]:
            with self.subTest(name=name, value=value), self.assertRaises(SettingsError) as caught:
                load_settings({name: value})
            self.assertIn(f"{name}={value!r}", str(caught.exception))
            self.assertIn(hint, str(caught.exception))


class DefaultsTests(unittest.TestCase):
    def test_every_setting_has_a_default_in_text_form(self):
        d = defaults()
        self.assertEqual(set(d), {f.name.upper() for f in Settings.__dataclass_fields__.values()})
        self.assertEqual(d["DESCRIBE"], "false")
        self.assertEqual(d["FRAME_EVERY"], "2.0")
        self.assertEqual(d["LLM_EXTRA_BODY"], '{"chat_template_kwargs": {"enable_thinking": false}}')
        self.assertEqual(d["DATA_DIR"], "/data")
        self.assertEqual(d["TELEGRAM_BOT_TOKEN"], "")


if __name__ == "__main__":
    unittest.main()
