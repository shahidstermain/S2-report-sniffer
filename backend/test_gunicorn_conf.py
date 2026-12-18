"""The gunicorn config binds loopback unless BIND is set explicitly (M-3)."""
import importlib
import os
import unittest
from unittest.mock import patch

import gunicorn_conf


class TestGunicornDefaultBind(unittest.TestCase):
    def _load_bind(self, env: dict[str, str]) -> str:
        with patch.dict(os.environ, env, clear=False):
            os.environ.pop("BIND", None)
            os.environ.update(env)
            return importlib.reload(gunicorn_conf).bind

    def test_default_bind_is_loopback(self):
        self.assertEqual(self._load_bind({}), "127.0.0.1:8000")

    def test_explicit_bind_is_respected(self):
        self.assertEqual(self._load_bind({"BIND": "0.0.0.0:8000"}), "0.0.0.0:8000")


if __name__ == "__main__":
    unittest.main()
