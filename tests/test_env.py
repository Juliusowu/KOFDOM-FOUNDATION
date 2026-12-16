"""Tests for the tiny local .env loader used by app.py."""

import os
import tempfile
import unittest
from unittest.mock import patch

from helpers import ROOT  # noqa: F401  (ensures project root is on sys.path)

from kofdom.env import load_dotenv


class DotEnvLoaderTests(unittest.TestCase):
    def write_env(self, content):
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".env", delete=False, encoding="utf-8"
        )
        self.addCleanup(os.unlink, handle.name)
        with handle:
            handle.write(content)
        return handle.name

    def test_missing_file_is_ignored(self):
        with patch.dict(os.environ, {}, clear=True):
            loaded = load_dotenv("/definitely/not/here/.env")
        self.assertEqual(loaded, {})

    def test_loads_values_and_ignores_comments_and_quotes(self):
        path = self.write_env(
            "\n# comment\n"
            "PLAIN=value\n"
            "export EXPORTED=another\n"
            "QUOTED=\"hello world\"\n"
            "SINGLE='single value'\n"
            "EMPTY=\n"
            "NOT_A_PAIR\n"
        )
        with patch.dict(os.environ, {}, clear=True):
            loaded = load_dotenv(path)
            self.assertEqual(os.environ["PLAIN"], "value")
            self.assertEqual(os.environ["EXPORTED"], "another")
            self.assertEqual(os.environ["QUOTED"], "hello world")
            self.assertEqual(os.environ["SINGLE"], "single value")
            self.assertEqual(os.environ["EMPTY"], "")
            self.assertNotIn("NOT_A_PAIR", os.environ)
        self.assertEqual(
            loaded,
            {
                "PLAIN": "value",
                "EXPORTED": "another",
                "QUOTED": "hello world",
                "SINGLE": "single value",
                "EMPTY": "",
            },
        )

    def test_existing_environment_wins(self):
        path = self.write_env("SECRET_KEY=from-file\nNEW_KEY=from-file\n")
        with patch.dict(
            os.environ, {"SECRET_KEY": "already-set"}, clear=True
        ):
            loaded = load_dotenv(path)
            self.assertEqual(os.environ["SECRET_KEY"], "already-set")
            self.assertEqual(os.environ["NEW_KEY"], "from-file")
        self.assertEqual(loaded, {"NEW_KEY": "from-file"})


if __name__ == "__main__":
    unittest.main()
