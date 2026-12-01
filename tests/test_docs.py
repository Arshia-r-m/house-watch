"""Keeps the documentation honest: every setting the code reads is described in
.env.example, and nothing documented there is unread.

The repository is not always visible from the tests (in the image only tests/
is mounted). The template and compose.yml are then mounted at / and found first.
"""
import ast
import re
import unittest
from pathlib import Path

import config

KEY = r"[A-Z][A-Z0-9_]*"


def config_defaults():
    source = ast.parse(Path(config.__file__).read_text())
    return {
        node.args[0].value: format_default(node.args[1].value)
        for node in ast.walk(source)
        if isinstance(node, ast.Call)
        and ast.unparse(node.func) in ("os.environ.get", "_number", "_flag")
        and len(node.args) >= 2
        and all(isinstance(arg, ast.Constant) for arg in node.args[:2])
    }


def format_default(value):
    return str(value).lower() if isinstance(value, bool) else str(value)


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
        self.defaults = config_defaults()
        self.text = self.example.read_text()
        self.documented = set(re.findall(rf"^#?({KEY})=", self.text, re.M))

    def test_every_setting_is_described(self):
        self.assertIn("GO2RTC_URL", self.defaults)
        self.assertEqual(self.defaults.keys() - self.documented, set(),
                         "read by config.py but missing from .env.example")

    def test_nothing_dead_is_documented(self):
        compose = repo_file("compose.yml")
        read_by_compose = set(re.findall(rf"\$\{{({KEY})", compose.read_text())) if compose else set()
        # Compose reads COMPOSE_PROFILES directly, without interpolation.
        self.assertEqual(self.documented - self.defaults.keys() - read_by_compose - {"COMPOSE_PROFILES"}, set(),
                         "in .env.example but read by neither config.py nor compose.yml")

    def test_defaults_in_the_template_match_the_code(self):
        """The template must show the defaults used by config.py."""
        mismatches = []
        for name, value in re.findall(rf"^#?({KEY})=(.*)$", self.text, re.M):
            if name in self.defaults and self.defaults[name] != value:
                mismatches.append(f"{name}: template says {value!r}, code defaults to {self.defaults[name]!r}")
        self.assertEqual(mismatches, [])


if __name__ == "__main__":
    unittest.main()
