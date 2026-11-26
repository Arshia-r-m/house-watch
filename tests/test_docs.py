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
    # Documented because Compose reads them, though not through ${...} in compose.yml
    COMPOSE_ONLY = {"COMPOSE_PROFILES"}
    READ = r'(?:environ\.get|_flag)\(\s*"([A-Z_]+)"'      # both ways config.py reads a setting

    def setUp(self):
        self.example = repo_file(".env.example")
        if self.example is None:
            self.skipTest(".env.example is not visible from the tests")
        self.source = Path(config.__file__).read_text()
        self.code = set(re.findall(self.READ, self.source))
        self.text = self.example.read_text()
        self.documented = set(re.findall(r"^#?([A-Z_]+)=", self.text, re.M))

    def test_every_setting_is_described(self):
        self.assertEqual(self.code - self.documented, set(),
                         "read by config.py but missing from .env.example")

    def test_nothing_dead_is_documented(self):
        compose = repo_file("compose.yml")
        read_by_compose = set(re.findall(r"\$\{([A-Z_]+)", compose.read_text())) if compose else set()
        self.assertEqual(self.documented - self.code - read_by_compose - self.COMPOSE_ONLY, set(),
                         "in .env.example but read by neither config.py nor compose.yml")

    def test_defaults_in_the_template_match_the_code(self):
        """A `#NAME=value` (or `NAME=value`) line must show what the code uses when NAME is unset."""
        skipped = ("PUID", "PGID", "TZ", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "COMPOSE_PROFILES")
        mismatches = []
        for name, value in re.findall(r"^#?([A-Z_]+)=(.*)$", self.text, re.M):
            if name in skipped:
                continue  # decided by the user or by compose.yml
            m = re.search(r'environ\.get\(\s*"%s",\s*"?([^")]+)"?\)' % name, self.source)
            default = m.group(1) if m else None
            m = re.search(r'_flag\(\s*"%s",\s*(True|False)\)' % name, self.source)
            default = default or (m.group(1).lower() if m else None)
            if default is not None and hasattr(config, default):
                default = getattr(config, default)  # the code refers to a module constant
            if default is not None and default != value:
                mismatches.append(f"{name}: template says {value!r}, code defaults to {default!r}")
        self.assertEqual(mismatches, [])


if __name__ == "__main__":
    unittest.main()
