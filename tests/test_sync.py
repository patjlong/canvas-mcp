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


class SyncTests(IsolatedEnv):
    def test_sync_writes_markdown_and_second_run_is_quiet(self):
        calls = []

        def tracking(cfg, path, params=None, paginate=True, max_pages=20):
            calls.append(path)
            return fake_api_get(cfg, path, params, paginate, max_pages)

        cfg = cv.load_config()
        with patch("canvas.api_get", tracking):
            buf = StringIO()
            with patch("sys.stdout", buf), patch("sys.stderr", StringIO()):
                cv.cmd_sync(cfg, _args())
            first = json.loads(buf.getvalue())
            buf2 = StringIO()
            with patch("sys.stdout", buf2), patch("sys.stderr", StringIO()):
                cv.cmd_sync(cfg, _args())
            second = json.loads(buf2.getvalue())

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
        self.assertNotIn("test-token", blob)

    def test_unknown_term_exits(self):
        os_term = "No Such Term"
        cfg = cv.load_config()
        buf = StringIO()
        with patch("canvas.api_get", fake_api_get), patch("sys.stderr", buf):
            with self.assertRaises(SystemExit):
                cv.cmd_sync(cfg, _args(term=os_term, json=False))
        self.assertIn("No Such Term", buf.getvalue())

    def test_file_digest_omits_the_signed_download_url(self):
        url = "https://files.example.com/widget?verifier=fictional-signature"
        files = [{"id": 9, "display_name": "Widget.txt", "url": url, "size": 5}]

        def files_api(cfg, path, params=None, paginate=True, max_pages=20):
            if path == f"courses/{CID}/files":
                return files
            if path == f"courses/{CID}/folders":
                return []
            return fake_api_get(cfg, path, params, paginate, max_pages)

        out = StringIO()
        with patch("canvas.api_get", files_api), patch("canvas.download_url") as download, \
                patch("sys.stdout", out), patch("sys.stderr", StringIO()):
            cv.cmd_sync(cv.load_config(), _args(files=True))
        self.assertEqual(download.call_args.args[0], url)
        link = f"https://canvas.example.edu/courses/{CID}/files/9"
        console = out.getvalue()
        digest = (self.root / "out" / "Example Term" / "_sync" /
                  "digest-latest.md").read_text(encoding="utf-8")
        for output in (console, digest):
            self.assertIn(link, output)
            self.assertNotIn("fictional-signature", output)
