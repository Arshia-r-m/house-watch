"""Keeps the documentation honest: every setting the code reads is described in
.env.example, and nothing documented there is unread.

The repository is not always visible from the tests (in the image only tests/
is mounted). The template and compose.yml are then mounted at / and found first.
"""
import re
import unittest
from pathlib import Path

import config


def repo_file(name):
    """A file of the repository, or None when the tests cannot see it."""
    if Path("/" + name).is_file():
        return Path("/" + name)
    for d in Path(__file__).resolve().parents:
        if (d / name).is_file():
            return d / name
    return None


class SettingsDocsTests(unittest.TestCase):
    def setUp(self):
        self.example = repo_file(".env.example")
        if self.example is None:
            self.skipTest(".env.example is not visible from the tests")
        self.code = set(re.findall(r'environ\.get\(\s*"([A-Z_]+)"',
                                   Path(config.__file__).read_text()))
        self.text = self.example.read_text()
        self.documented = set(re.findall(r"^#?([A-Z_]+)=", self.text, re.M))

    def test_every_setting_is_described(self):
        self.assertEqual(self.code - self.documented, set(),
                         "read by config.py but missing from .env.example")

    def test_nothing_dead_is_documented(self):
        compose = repo_file("compose.yml")
        read_by_compose = set(re.findall(r"\$\{([A-Z_]+)", compose.read_text())) if compose else set()
        self.assertEqual(self.documented - self.code - read_by_compose, set(),
                         "in .env.example but read by neither config.py nor compose.yml")

    def test_defaults_in_the_template_match_the_code(self):
        """A commented `#NAME=value` must show the value the code uses when NAME is unset."""
        source = Path(config.__file__).read_text()
        mismatches = []
        for name, value in re.findall(r"^#([A-Z_]+)=(.*)$", self.text, re.M):
            if name in ("PUID", "PGID", "TZ", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
                continue  # decided by the user or by compose.yml
            m = re.search(r'environ\.get\(\s*"%s",\s*"?([^")]+)"?\)' % name, source)
            if m and m.group(1) != value:
                mismatches.append(f"{name}: template says {value!r}, code defaults to {m.group(1)!r}")
        self.assertEqual(mismatches, [])


if __name__ == "__main__":
    unittest.main()
