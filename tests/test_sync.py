import argparse
import json
from io import StringIO
from unittest.mock import patch

from support import IsolatedEnv
import canvas as cv
from fake_canvas import CID, fake_api_get


def _args(**overrides):
    values = dict(term=None, course=None, files=False, max_file_mb=50.0, json=True)
    values.update(overrides)
    return argparse.Namespace(**values)


def _parse_json(text):
    start = text.find("\n{")
    if start == -1:
        start = text.find("{")
    else:
        start += 1
    return json.loads(text[start:])


class SyncTests(IsolatedEnv):
    def test_sync_writes_markdown_and_second_run_is_quiet(self):
        calls = []

        def tracking(cfg, path, params=None, paginate=True, max_pages=20):
            calls.append(path)
            return fake_api_get(cfg, path, params, paginate, max_pages)

        cfg = cv.load_config()
        with patch("canvas.api_get", tracking):
            buf = StringIO()
            with patch("sys.stdout", buf):
                cv.cmd_sync(cfg, _args())
            first = _parse_json(buf.getvalue())
            buf2 = StringIO()
            with patch("sys.stdout", buf2):
                cv.cmd_sync(cfg, _args())
            second = _parse_json(buf2.getvalue())

        self.assertGreater(len(first["changes"]), 0)
        self.assertEqual(second["changes"], [])
        titles = {item["title"] for item in first["changes"]}
        self.assertIn("Lab 1 Hello Widget", titles)
        self.assertIn("Welcome", titles)

        course = self.root / "out" / "Example Term" / "DEMO 210 - Example Systems"
        syllabus = (course / "syllabus.md").read_text(encoding="utf-8")
        self.assertIn("week 1", syllabus)
        self.assertIn("https://example.com/week-1", syllabus)
        self.assertNotIn("alert", syllabus)
        overview = (course / f"{course.name}.md").read_text(encoding="utf-8")
        self.assertIn("Dr. Avery Quinn", overview)
        self.assertIn("https://canvas.example.edu", overview)
        self.assertTrue((course / "assignments" / "Lab 1 Hello Widget.md").is_file())
        self.assertIn("Read chapter 1",
                      (course / "pages" / "Week 1.md").read_text(encoding="utf-8"))
        inbox = (self.root / "out" / "inbox.md").read_text(encoding="utf-8")
        self.assertIn("Jordan Example", inbox)
        self.assertIn("See you in the lab.", inbox)
        digest = (self.root / "out" / "Example Term" / "_sync" / "digest-latest.md")
        self.assertIn("No changes since last sync.", digest.read_text(encoding="utf-8"))
        self.assertEqual(calls.count(f"courses/{CID}/pages/week-1"), 1)

        blob = "\n".join(
            p.read_text(encoding="utf-8")
            for p in (self.root / "out").rglob("*.md"))
        self.assertNotIn("jm" + "u.edu", blob)

    def test_unknown_term_exits(self):
        os_term = "No Such Term"
        cfg = cv.load_config()
        buf = StringIO()
        with patch("canvas.api_get", fake_api_get), patch("sys.stderr", buf):
            with self.assertRaises(SystemExit):
                cv.cmd_sync(cfg, _args(term=os_term, json=False))
        self.assertIn("No Such Term", buf.getvalue())
