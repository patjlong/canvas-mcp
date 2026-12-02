import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _request_calls(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "Request":
                found.append(node)
    return found


class ReadOnlyTests(unittest.TestCase):
    def test_canvas_requests_are_get_only(self):
        calls = _request_calls(ROOT / "canvas.py")
        self.assertGreaterEqual(len(calls), 1)
        for call in calls:
            self.assertEqual(len(call.args), 1)
            self.assertEqual([kw.arg for kw in call.keywords], ["headers"])

    def test_mcp_server_does_not_build_http_requests(self):
        self.assertEqual(_request_calls(ROOT / "canvas_mcp.py"), [])

    def test_repo_has_no_school_or_vault_defaults(self):
        banned = [
            "jm" + "u.edu",
            ".ko" + "da",
            "DA" + "WG",
            "Personal" + "/01 School",
            "CANVAS_" + "VAULT",
        ]
        for path in ROOT.rglob("*"):
            if not path.is_file():
                continue
            if any(part in {".git", "__pycache__"} for part in path.parts):
                continue
            if path.suffix.lower() not in {".py", ".md", ".ps1", ".example", ".json", ""} \
                    and path.name not in {"canvas", "LICENSE"}:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for needle in banned:
                self.assertNotIn(needle, text, f"{path.name} contains {needle}")


if __name__ == "__main__":
    unittest.main()
