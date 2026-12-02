import json
import os
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from support import IsolatedEnv
import canvas as cv


class ConfigTests(IsolatedEnv):
    def test_env_token_and_base_url(self):
        cfg = cv.load_config()
        self.assertEqual(cfg["base_url"], "https://canvas.example.edu")
        self.assertEqual(cfg["token"], "test-token")
        self.assertNotIn("token", json.dumps({k: v for k, v in cfg.items() if k != "token"}))

    def test_missing_base_url_names_the_example(self):
        os.environ.pop("CANVAS_BASE_URL", None)
        buf = StringIO()
        with patch("sys.stderr", buf):
            with self.assertRaises(SystemExit) as raised:
                cv.load_config()
        self.assertEqual(raised.exception.code, 1)
        self.assertIn("https://canvas.example.edu", buf.getvalue())

    def test_file_base_url_used_when_env_unset(self):
        os.environ.pop("CANVAS_BASE_URL", None)
        path = cv.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "base_url": "https://canvas.example.org",
            "default_term": "Other Term",
        }), encoding="utf-8")
        os.environ.pop("CANVAS_DEFAULT_TERM", None)
        cfg = cv.load_config()
        self.assertEqual(cfg["base_url"], "https://canvas.example.org")
        self.assertEqual(cfg["default_term"], "Other Term")

    def test_env_base_url_wins_over_file(self):
        path = cv.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "base_url": "https://canvas.example.org",
        }), encoding="utf-8")
        cfg = cv.load_config()
        self.assertEqual(cfg["base_url"], "https://canvas.example.edu")

    def test_file_token_is_ignored(self):
        os.environ.pop("CANVAS_TOKEN", None)
        path = cv.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "base_url": "https://canvas.example.edu",
            "token": "file-token",
        }), encoding="utf-8")
        buf = StringIO()
        with patch("canvas.token_from_keychain", return_value="kc-token"):
            os.environ.pop("CANVAS_DISABLE_KEYCHAIN", None)
            with patch("sys.stderr", buf):
                cfg = cv.load_config()
        self.assertEqual(cfg["token"], "kc-token")
        self.assertIn("ignored", buf.getvalue())
        self.assertNotIn("file-token", buf.getvalue())

    def test_missing_token_exits(self):
        os.environ.pop("CANVAS_TOKEN", None)
        buf = StringIO()
        with patch("sys.stderr", buf):
            with self.assertRaises(SystemExit):
                cv.load_config()
        self.assertIn("no Canvas token", buf.getvalue())

    def test_default_output_dir_is_under_cwd(self):
        os.environ.pop("CANVAS_OUTPUT_DIR", None)
        cfg = cv.load_config()
        os.chdir(self.root)
        self.assertEqual(cv.output_root(cfg), self.root / "canvas-out")

    def test_output_dir_from_env(self):
        cfg = cv.load_config()
        self.assertEqual(cv.output_root(cfg), Path(os.environ["CANVAS_OUTPUT_DIR"]))

    def test_credential_blob_decoding(self):
        self.assertEqual(cv._decode_credential_blob(b""), "")
        self.assertEqual(
            cv._decode_credential_blob("example-token".encode("utf-16-le")),
            "example-token")
        self.assertEqual(cv._decode_credential_blob(b"plain-token"), "plain-token")

    def test_keychain_disable_short_circuits(self):
        with patch("canvas._token_from_windows", return_value="should-not-be-read") as win:
            self.assertEqual(cv.token_from_keychain(), "")
            win.assert_not_called()


if __name__ == "__main__":
    unittest.main()
