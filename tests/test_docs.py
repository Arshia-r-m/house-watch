"""Keeps the documentation honest: .env.example must list every setting with the
default the code uses, and nothing it lists may be unread.

The repository is not always visible from the tests (in the image only tests/
is mounted). The template and compose.yml are then mounted at / and found first.
"""
import re
import unittest
from pathlib import Path

from housewatch import config


def repo_file(name):
    """A file of the repository, or None when the tests cannot see it."""
    if Path("/" + name).is_file():
        return Path("/" + name)
    for d in Path(__file__).resolve().parents:
        if (d / name).is_file():
            return d / name
    return None


class SettingsDocsTests(unittest.TestCase):
    # Documented although the code reads them nowhere: Compose's own switch for profiles
    # Read by Compose, but not through ${...} in compose.yml: one is a Compose switch,
    # the other is interpolated in compose.external-go2rtc.yml.
    COMPOSE_ONLY = {"COMPOSE_PROFILES", "GO2RTC_NETWORK"}
    # Filled in by the user; the template shows them empty
    NO_DEFAULT_SHOWN = {"TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"}

    def setUp(self):
        example = repo_file(".env.example")
        if example is None:
            self.skipTest(".env.example is not visible from the tests")
        self.text = example.read_text()
        self.documented = set(re.findall(r"^#?([A-Z][A-Z0-9_]*)=", self.text, re.M))
        compose = repo_file("compose.yml")
        self.read_by_compose = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", compose.read_text())) if compose else set()

    def test_every_setting_is_described(self):
        self.assertEqual(set(config.defaults()) - self.documented, set(),
                         "read by the code but missing from .env.example")

    def test_nothing_dead_is_documented(self):
        self.assertEqual(self.documented - set(config.defaults()) - self.read_by_compose
                         - self.COMPOSE_ONLY, set(),
                         "in .env.example but read by neither the code nor compose.yml")

    def test_defaults_in_the_template_match_the_code(self):
        """A `#NAME=value` line must show what the code uses when NAME is unset."""
        wrong = {}
        for name, default in config.defaults().items():
            if name in self.NO_DEFAULT_SHOWN:
                continue
            m = re.search(rf"^#?{name}=(.*)$", self.text, re.M)
            shown = m.group(1) if m else ""
            if shown != default:
                wrong[name] = f"template says {shown!r}, code defaults to {default!r}"
        self.assertEqual(wrong, {})


if __name__ == "__main__":
    unittest.main()
