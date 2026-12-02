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

    def test_example_config_uses_fictional_canvas_host(self):
        example = (ROOT / ".env.example").read_text(encoding="utf-8")
        base = [line for line in example.splitlines() if line.startswith("CANVAS_BASE_URL=")]
        self.assertEqual(base, ["CANVAS_BASE_URL=https://canvas.example.edu"])


if __name__ == "__main__":
    unittest.main()
