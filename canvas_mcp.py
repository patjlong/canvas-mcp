#!/usr/bin/env python3
"""Read-only Canvas MCP server (stdlib only) for any MCP client.

Reuses canvas.py's HTTP client. The Canvas token comes from CANVAS_TOKEN or
the OS keychain, so it is not written into this repo or into a client config
when you use the keychain.

    python canvas_mcp.py                    stdio transport
    python canvas_mcp.py --http             HTTP on 127.0.0.1:8799/mcp
                                            (set CANVAS_MCP_SECRET; clients send
                                            Authorization: Bearer <secret>)

Every tool is a GET. Nothing here can submit, post, message, edit, or delete.
"""
import argparse
import hmac
import json
import os
import sys
import urllib.error
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import canvas as cv  # noqa: E402

PROTOCOL = "2025-06-18"
_cfg = None


def cfg():
    global _cfg
    if _cfg is None:
        try:
            _cfg = cv.load_config()
        except SystemExit:
            raise RuntimeError(
                "Canvas is not configured. Set CANVAS_BASE_URL and a token "
                "via CANVAS_TOKEN or the OS keychain.")
    return _cfg


def mcp_secret():
    return (os.environ.get("CANVAS_MCP_SECRET") or "").strip()


def http_authorized(path, authorization, secret):
    """Local HTTP auth. Bearer header on /mcp, or the secret as a path segment.

    The path form exists for clients that cannot set a header. Prefer the header:
    a secret in the path can land in client logs.
    """
    path = (path or "").split("?")[0]
    header_ok = hmac.compare_digest(authorization or "", f"Bearer {secret}") and path == "/mcp"
    path_ok = hmac.compare_digest(path, f"/mcp/{secret}")
    return bool(header_ok or path_ok)


def _term_courses(term=None):
    return cv.pick_courses(cfg(), term or cfg()["default_term"], None)


def t_profile(a):
    p = cv.api_get(cfg(), "users/self/profile")
    return {"name": p.get("name"), "id": p.get("id"), "email": p.get("primary_email")}


def t_courses(a):
    term = "all" if a.get("all_terms") else a.get("term")
    return [{"id": c["id"], "name": cv.course_label(c), "term": (c.get("term") or {}).get("name")}
            for c in _term_courses(term)]


def t_todo(a):
    out = []
    for it in cv.api_get(cfg(), "users/self/todo", {"per_page": 50}):
        x = it.get("assignment") or {}
        out.append({"course": it.get("context_name"), "assignment": x.get("name"),
                    "due": x.get("due_at"), "url": x.get("html_url")})
    return out


def t_upcoming(a):
    return [{"when": it.get("start_at") or (it.get("assignment") or {}).get("due_at"),
             "title": it.get("title"), "course": it.get("context_name")}
            for it in cv.api_get(cfg(), "users/self/upcoming_events", {"per_page": 50})]


def t_due(a):
    # Built from per-course assignments: the planner endpoint misses new courses.
    now = cv.now_local()
    horizon = now + timedelta(days=max(1, int(a.get("days", 14))))
    rows = []
    for c in _term_courses(a.get("term")):
        for x in cv.api_get_safe(cfg(), f"courses/{c['id']}/assignments",
                                 {"per_page": 100, "include[]": ["submission"]}):
            due = x.get("due_at")
            if not due:
                continue
            try:
                from datetime import datetime
                dt = datetime.fromisoformat(due.replace("Z", "+00:00")).astimezone()
            except Exception:
                continue
            if now <= dt <= horizon:
                rows.append({"due": due, "course": cv.course_label(c), "assignment": x.get("name"),
                             "status": (x.get("submission") or {}).get("workflow_state", "unsubmitted"),
                             "url": x.get("html_url")})
    return sorted(rows, key=lambda r: r["due"])


def t_assignments(a):
    cid = int(a["course_id"])
    return [{"id": x["id"], "name": x.get("name"), "due": x.get("due_at"),
             "points": x.get("points_possible"), "url": x.get("html_url"),
             "status": (x.get("submission") or {}).get("workflow_state"),
             "score": (x.get("submission") or {}).get("score"),
             "description": cv.html_to_md(x.get("description") or "")[:4000]}
            for x in cv.api_get_safe(cfg(), f"courses/{cid}/assignments",
                                     {"per_page": 100, "include[]": ["submission"]})]


def t_announcements(a):
    ids = [int(a["course_id"])] if a.get("course_id") else [c["id"] for c in _term_courses()]
    out = []
    for cid in ids:
        for x in cv.api_get_safe(cfg(), "announcements",
                                 {"context_codes[]": f"course_{cid}", "per_page": 20}):
            out.append({"course_id": cid, "title": x.get("title"), "posted": x.get("posted_at"),
                        "body": cv.html_to_md(x.get("message") or "")[:3000], "url": x.get("html_url")})
    return sorted(out, key=lambda r: r["posted"] or "", reverse=True)[:40]


def t_grades(a):
    return [{"course": cv.course_label(c), "id": c["id"],
             "current_score": (c.get("enrollments") or [{}])[0].get("computed_current_score"),
             "current_grade": (c.get("enrollments") or [{}])[0].get("computed_current_grade")}
            for c in cv.api_get(cfg(), "courses", {"include[]": ["term", "total_scores"],
                                                   "enrollment_state": "active", "per_page": 100})
            if (c.get("term") or {}).get("name") == cfg()["default_term"]]


def t_get(a):
    path = a["path"].lstrip("/")
    if path.startswith("api/v1/"):
        path = path[7:]
    if path.startswith("http"):
        raise ValueError("pass a path like courses/123/modules, not a full URL")
    return cv.api_get(cfg(), path, a.get("params") or {}, max_pages=int(a.get("max_pages", 3)))


def _s(props=None, req=None):
    return {"type": "object", "properties": props or {}, "required": req or []}


TOOLS = {
    "canvas_profile": ("Who the Canvas token belongs to.", _s(), t_profile),
    "canvas_courses": ("Active Canvas courses for the current term.",
                       _s({"term": {"type": "string"}, "all_terms": {"type": "boolean"}}), t_courses),
    "canvas_todo": ("Canvas to-do list.", _s(), t_todo),
    "canvas_upcoming": ("Upcoming Canvas events (about the next week).", _s(), t_upcoming),
    "canvas_due": ("Assignments due in the next N days across all courses, with submission status. "
                   "Prefer this over canvas_upcoming.",
                   _s({"days": {"type": "integer", "default": 14}, "term": {"type": "string"}}), t_due),
    "canvas_assignments": ("Assignments, points, submission status and descriptions for one course.",
                           _s({"course_id": {"type": "integer"}}, ["course_id"]), t_assignments),
    "canvas_announcements": ("Recent announcements; one course or all current ones.",
                             _s({"course_id": {"type": "integer"}}), t_announcements),
    "canvas_grades": ("Current score and grade per course.", _s(), t_grades),
    "canvas_get": ("Escape hatch: GET any Canvas API v1 path, e.g. courses/123/modules. Read-only.",
                   _s({"path": {"type": "string"}, "params": {"type": "object"},
                       "max_pages": {"type": "integer", "default": 3}}, ["path"]), t_get),
}


def handle(msg):
    """Return a JSON-RPC response dict, or None for notifications."""
    mid, method = msg.get("id"), msg.get("method", "")
    if mid is None:
        return None
    ok = lambda r: {"jsonrpc": "2.0", "id": mid, "result": r}
    err = lambda c, m: {"jsonrpc": "2.0", "id": mid, "error": {"code": c, "message": m}}
    if method == "initialize":
        return ok({"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                   "serverInfo": {"name": "canvas", "version": "1.0.0"}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [{"name": n, "description": d, "inputSchema": s,
                              "annotations": {"readOnlyHint": True, "openWorldHint": True}}
                             for n, (d, s, _) in TOOLS.items()]})
    if method == "tools/call":
        p = msg.get("params") or {}
        if p.get("name") not in TOOLS:
            return err(-32602, f"unknown tool {p.get('name')}")
        try:
            data = TOOLS[p["name"]][2](p.get("arguments") or {})
            return ok({"content": [{"type": "text", "text": json.dumps(data, indent=1, default=str)}]})
        except urllib.error.HTTPError as e:
            text = f"Canvas HTTP {e.code}: {e.reason}"
        except Exception as e:
            text = f"{type(e).__name__}: {e}"
        return ok({"content": [{"type": "text", "text": text}], "isError": True})
    return err(-32601, f"method not found: {method}")


def run_stdio():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            resp = handle(json.loads(line))
        except Exception as e:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(e)}}
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


def run_http(port):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    secret = mcp_secret()
    if not secret:
        sys.exit("set CANVAS_MCP_SECRET to a long random string before using --http")

    class H(BaseHTTPRequestHandler):
        def _send(self, code, body=b"", ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if not http_authorized(self.path, self.headers.get("Authorization", ""), secret):
                return self._send(401, b'{"error":"unauthorized"}')
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            try:
                msg = json.loads(raw)
            except Exception:
                return self._send(400)
            batch = msg if isinstance(msg, list) else [msg]
            out = [r for r in (handle(m) for m in batch) if r is not None]
            if not out:
                return self._send(202)
            self._send(200, json.dumps(out if isinstance(msg, list) else out[0]).encode())

        def do_GET(self):
            self._send(405)

        def log_message(self, *a):
            pass

    print(f"canvas MCP on http://127.0.0.1:{port}/mcp", file=sys.stderr)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--http", action="store_true")
    ap.add_argument("--port", type=int, default=8799)
    a = ap.parse_args()
    run_http(a.port) if a.http else run_stdio()
