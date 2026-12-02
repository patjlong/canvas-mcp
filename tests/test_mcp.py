import json
import os
from datetime import datetime, timezone
from unittest.mock import patch

from support import IsolatedEnv
import canvas_mcp as mcp
from fake_canvas import CID, fake_api_get

FIXED_NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


def _call(name, arguments=None):
    return mcp.handle({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    })


def _payload(resp):
    body = resp["result"]["content"][0]["text"]
    return json.loads(body)


class McpTests(IsolatedEnv):
    def test_initialize_and_readonly_annotations(self):
        init = mcp.handle({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {},
        })
        self.assertEqual(init["result"]["protocolVersion"], mcp.PROTOCOL)
        self.assertEqual(init["result"]["serverInfo"]["name"], "canvas")
        listed = mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = listed["result"]["tools"]
        self.assertEqual(len(tools), len(mcp.TOOLS))
        for tool in tools:
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            for banned in ("submit", "create", "update", "delete", "post", "message"):
                self.assertNotIn(banned, tool["name"])

    def test_notification_has_no_response(self):
        self.assertIsNone(mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_unknown_tool(self):
        resp = _call("canvas_submit", {"course_id": CID})
        self.assertEqual(resp["error"]["code"], -32602)

    def test_tools_use_the_mocked_api(self):
        with patch("canvas.api_get", fake_api_get), \
                patch("canvas.now_local", return_value=FIXED_NOW):
            profile = _payload(_call("canvas_profile"))
            courses = _payload(_call("canvas_courses"))
            due = _payload(_call("canvas_due", {"days": 14}))
            grades = _payload(_call("canvas_grades"))
            assignments = _payload(_call("canvas_assignments", {"course_id": CID}))
        self.assertEqual(profile["name"], "Alex Example")
        self.assertEqual(profile["email"], "alex@example.com")
        self.assertEqual(courses[0]["id"], CID)
        self.assertEqual(courses[0]["name"], "DEMO 210 - Example Systems")
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0]["assignment"], "Lab 1 Hello Widget")
        self.assertEqual(due[0]["status"], "unsubmitted")
        self.assertEqual(grades[0]["current_grade"], "A")
        self.assertEqual(grades[0]["current_score"], 95)
        self.assertIn("Write a short example.", assignments[0]["description"])

    def test_canvas_get_rejects_a_full_url(self):
        resp = _call("canvas_get", {"path": "https://canvas.example.edu/api/v1/courses"})
        self.assertTrue(resp["result"]["isError"])
        self.assertIn("not a full URL", resp["result"]["content"][0]["text"])

    def test_grades_without_default_term_lists_active_courses(self):
        os.environ.pop("CANVAS_DEFAULT_TERM")
        with patch("canvas.api_get", fake_api_get):
            grades = _payload(_call("canvas_grades"))
        self.assertEqual(grades[0]["id"], CID)

    def test_http_auth_header_and_path(self):
        secret = "local-test-secret"
        self.assertTrue(mcp.http_authorized("/mcp", f"Bearer {secret}", secret))
        self.assertTrue(mcp.http_authorized(f"/mcp?x=1", f"Bearer {secret}", secret))
        self.assertFalse(mcp.http_authorized("/mcp", "Bearer wrong-secret", secret))
        self.assertFalse(mcp.http_authorized("/mcp", "Bearer invalid\u00e9", secret))
        self.assertTrue(mcp.http_authorized(f"/mcp/{secret}", "", secret))
        self.assertFalse(mcp.http_authorized("/mcp/wrong-secret", "", secret))
        self.assertFalse(mcp.http_authorized("/mcp", "", secret))
