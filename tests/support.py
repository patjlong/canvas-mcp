"""Shared fixtures. Not collected as a test module."""

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ENV_KEYS = (
    "CANVAS_TOKEN",
    "CANVAS_BASE_URL",
    "CANVAS_OUTPUT_DIR",
    "CANVAS_DEFAULT_TERM",
    "CANVAS_CONFIG_DIR",
    "CANVAS_CONFIG",
    "CANVAS_STATE_PATH",
    "CANVAS_DISABLE_KEYCHAIN",
    "CANVAS_MCP_SECRET",
)


class IsolatedEnv(unittest.TestCase):
    """Point config, state, and output at a temp dir. Never touch a real token."""

    def setUp(self):
        self._cwd = os.getcwd()
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(lambda: os.chdir(self._cwd))
        self.root = Path(self._tmp.name)
        self._saved = {key: os.environ.get(key) for key in ENV_KEYS}
        os.environ["CANVAS_CONFIG_DIR"] = str(self.root / "cfg")
        os.environ["CANVAS_DISABLE_KEYCHAIN"] = "1"
        os.environ["CANVAS_BASE_URL"] = "https://canvas.example.edu"
        os.environ["CANVAS_TOKEN"] = "test-token"
        os.environ["CANVAS_OUTPUT_DIR"] = str(self.root / "out")
        os.environ["CANVAS_DEFAULT_TERM"] = "Example Term"
        for key in ("CANVAS_CONFIG", "CANVAS_STATE_PATH", "CANVAS_MCP_SECRET"):
            os.environ.pop(key, None)
        import canvas_mcp
        canvas_mcp._cfg = None

    def tearDown(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        import canvas_mcp
        canvas_mcp._cfg = None
