from datetime import datetime, timezone
from io import StringIO
from unittest.mock import patch

from support import IsolatedEnv
import canvas as cv
from fake_canvas import CID, COURSE


class CliTests(IsolatedEnv):
    def test_due_cli_uses_the_requested_window(self):
        now = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
        assignments = [
            {"name": "Later assignment", "due_at": "2026-06-05T12:00:00Z"},
            {"name": "Boundary assignment", "due_at": "2026-06-02T12:00:00Z"},
            {"name": "Past assignment", "due_at": "2026-06-01T11:59:59Z"},
            {"name": "Undated assignment", "due_at": None},
        ]
        for days in (1, 4):
            with self.subTest(days=days):
                out = StringIO()
                with patch("sys.argv", ["canvas", "due", "--days", str(days)]), \
                        patch("sys.stdout", out), \
                        patch("canvas.now_local", return_value=now), \
                        patch("canvas.api_get", side_effect=[[COURSE], assignments]) as get:
                    cv.main()
                result = out.getvalue()
                self.assertIn("Boundary assignment", result)
                self.assertEqual("Later assignment" in result, days == 4)
                self.assertNotIn("Past assignment", result)
                self.assertNotIn("Undated assignment", result)
                path, params = get.call_args.args[1:]
                self.assertEqual(path, f"courses/{CID}/assignments")
                self.assertNotIn("bucket", params)
