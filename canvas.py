#!/usr/bin/env python3
"""canvas.py - Canvas LMS sync CLI.

The CLI is the deterministic half. It pulls courses, assignments, and the
inbox into local markdown and can print a JSON digest (`sync --json`).
An assistant can read that digest. It is not given a way to submit, post,
or message.

Config (optional, no secrets): ~/.config/canvas-mcp/config.json
    {"base_url": "https://canvas.example.edu",
     "default_term": "Example Term",
     "output_dir": "./canvas-out"}
A "token" key in that file is ignored. The token comes from CANVAS_TOKEN
or the OS keychain (service "canvas-mcp", account "canvas").

Env: CANVAS_BASE_URL, CANVAS_TOKEN, CANVAS_OUTPUT_DIR, CANVAS_DEFAULT_TERM,
     CANVAS_CONFIG_DIR, CANVAS_CONFIG, CANVAS_STATE_PATH.
     CANVAS_DISABLE_KEYCHAIN=1 skips the keychain lookup.

State: ~/.config/canvas-mcp/state.json (what this machine has already seen)

Output layout (under the output dir):
  inbox.md
  <term>/<Course>/<Course>.md     course overview
  <term>/<Course>/syllabus.md
  <term>/<Course>/assignments/*.md
  <term>/<Course>/announcements/*.md
  <term>/<Course>/discussions/*.md
  <term>/<Course>/pages/*.md
  <term>/<Course>/modules.md
  <term>/<Course>/calendar.md
  <term>/<Course>/files/**        downloaded course files
  <term>/_sync/digest-latest.md   what changed on the most recent sync
  <term>/_sync/changelog.md       dated append-only history of changes

Stdlib only on purpose: runs on Windows, macOS, and Linux with no pip installs.
Every Canvas call in this file is an HTTP GET.
"""

import argparse
import hashlib
import io
import json
import os
import posixpath
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

# Windows consoles default to cp1252; course content is full of unicode.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

KEYCHAIN_SERVICE = "canvas-mcp"
KEYCHAIN_ACCOUNT = "canvas"
UA = "canvas-mcp/1.0"


# ---------------------------------------------------------------- config ----

def config_dir():
    override = os.environ.get("CANVAS_CONFIG_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / "canvas-mcp"


def config_path():
    override = os.environ.get("CANVAS_CONFIG", "").strip()
    if override:
        return Path(override).expanduser()
    return config_dir() / "config.json"


def state_path():
    override = os.environ.get("CANVAS_STATE_PATH", "").strip()
    if override:
        return Path(override).expanduser()
    return config_dir() / "state.json"


def _keychain_disabled():
    return os.environ.get("CANVAS_DISABLE_KEYCHAIN", "").strip().lower() in ("1", "true", "yes")


def _decode_credential_blob(blob):
    """Windows CredRead blobs are UTF-16LE when stored by cmdkey."""
    if not blob:
        return ""
    if len(blob) % 2 == 0 and b"\x00" in blob:
        try:
            return blob.decode("utf-16-le").strip("\x00").strip()
        except Exception:
            pass
    return blob.decode("utf-8", errors="replace").strip("\x00").strip()


def _token_from_windows():
    import ctypes
    from ctypes import wintypes

    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD),
                    ("dwHighDateTime", wintypes.DWORD)]

    class CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi32.CredReadW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
    advapi32.CredReadW.restype = wintypes.BOOL
    advapi32.CredFree.argtypes = [ctypes.c_void_p]

    def _read(target):
        pcred = ctypes.POINTER(CREDENTIALW)()
        if not advapi32.CredReadW(target, 1, 0, ctypes.byref(pcred)):
            return ""
        try:
            cred = pcred.contents
            blob = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
        finally:
            advapi32.CredFree(pcred)
        return _decode_credential_blob(blob)

    for target in (KEYCHAIN_SERVICE, f"LegacyGeneric:target={KEYCHAIN_SERVICE}"):
        token = _read(target)
        if token:
            return token
    return ""


def _token_from_macos():
    import subprocess
    proc = subprocess.run(
        ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE,
         "-a", KEYCHAIN_ACCOUNT, "-w"],
        capture_output=True, text=True, timeout=10)
    if proc.returncode != 0:
        return ""
    return (proc.stdout or "").strip()


def _token_from_linux():
    import shutil
    import subprocess
    if not shutil.which("secret-tool"):
        return ""
    proc = subprocess.run(
        ["secret-tool", "lookup", "service", KEYCHAIN_SERVICE,
         "account", KEYCHAIN_ACCOUNT],
        capture_output=True, text=True, timeout=10)
    if proc.returncode != 0:
        return ""
    return (proc.stdout or "").strip()


def token_from_keychain():
    """Read the Canvas token from the OS keychain. Never raises; returns ""."""
    if _keychain_disabled():
        return ""
    try:
        if sys.platform == "win32":
            return _token_from_windows()
        if sys.platform == "darwin":
            return _token_from_macos()
        if sys.platform.startswith("linux"):
            return _token_from_linux()
    except Exception:
        return ""
    return ""


def resolve_token(file_cfg):
    """Token from CANVAS_TOKEN, else the OS keychain. Never from a file."""
    if str((file_cfg or {}).get("token") or "").strip():
        print("canvas: warning: a token key in the config file is ignored. "
              "Set CANVAS_TOKEN or store the token in the OS keychain "
              f"(service {KEYCHAIN_SERVICE}, account {KEYCHAIN_ACCOUNT}).",
              file=sys.stderr)
    env = (os.environ.get("CANVAS_TOKEN") or "").strip()
    if env:
        return env
    return (token_from_keychain() or "").strip()


def load_config():
    cfg = {}
    path = config_path()
    if path.exists():
        try:
            cfg = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            die(f"could not parse {path}: {e}")
    if not isinstance(cfg, dict):
        die(f"config must be a JSON object: {path}")
    base = (os.environ.get("CANVAS_BASE_URL") or cfg.get("base_url") or "")
    base = str(base).strip().rstrip("/")
    try:
        url = urllib.parse.urlsplit(base)
        url_origin(base)
        if url.query or url.fragment:
            raise ValueError
    except ValueError:
        die("no valid Canvas base URL. Set CANVAS_BASE_URL or base_url in the config "
            "file. Use HTTPS (or HTTP on loopback). Example: https://canvas.example.edu")
    token = resolve_token(cfg)
    cfg.pop("token", None)
    cfg["base_url"] = base
    cfg["token"] = token
    if "CANVAS_OUTPUT_DIR" in os.environ and os.environ["CANVAS_OUTPUT_DIR"].strip():
        cfg["output_dir"] = os.environ["CANVAS_OUTPUT_DIR"].strip()
    else:
        cfg["output_dir"] = str(cfg.get("output_dir") or "").strip()
    if "CANVAS_DEFAULT_TERM" in os.environ:
        cfg["default_term"] = os.environ.get("CANVAS_DEFAULT_TERM", "")
    else:
        cfg["default_term"] = str(cfg.get("default_term") or "")
    if not cfg["token"]:
        die("no Canvas token. Set CANVAS_TOKEN or store it in the OS keychain "
            f"(service {KEYCHAIN_SERVICE}, account {KEYCHAIN_ACCOUNT}).")
    if not all(33 <= ord(c) <= 126 for c in token):
        die("invalid Canvas token format")
    return cfg


def output_root(cfg):
    chosen = str(cfg.get("output_dir") or "").strip()
    if chosen:
        return Path(chosen).expanduser()
    return Path.cwd() / "canvas-out"


def load_state():
    path = state_path()
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"items": {}, "files": {}, "last_sync": None}


def save_state(state):
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1), encoding="utf-8")


def die(msg):
    print(f"canvas: error: {msg}", file=sys.stderr)
    sys.exit(1)


# ------------------------------------------------------------------- http ----

def url_origin(url):
    parsed = urllib.parse.urlsplit(url)
    loopback = parsed.hostname in ("localhost", "127.0.0.1", "::1")
    if (not parsed.hostname or parsed.username is not None
            or (parsed.scheme != "https" and not (parsed.scheme == "http" and loopback))):
        raise ValueError("expected an HTTPS URL or a loopback HTTP URL")
    port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    return parsed.scheme, parsed.hostname, port


class _CanvasRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, allow_external):
        self.allow_external = allow_external

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        external = url_origin(req.full_url) != url_origin(newurl)
        if external and not self.allow_external:
            raise ValueError("Canvas API redirect changed origin")
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if external:
            redirected.remove_header("Authorization")
        return redirected


def _request(url, headers, timeout=60, *, allow_external=False):
    """GET only. Request() with no data and no method is an HTTP GET.
    This client never sends POST, PUT, PATCH, or DELETE to Canvas."""
    req = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener(_CanvasRedirects(allow_external))
    return opener.open(req, timeout=timeout)


def api_raw(cfg, path, params=None):
    """One GET against the API. Returns (parsed_json, link_header)."""
    if path.startswith("http"):
        url = path
    else:
        url = f"{cfg['base_url']}/api/v1/{path.lstrip('/')}"
    if url_origin(url) != url_origin(cfg["base_url"]):
        raise ValueError("Canvas API URL changed origin")
    if params:
        sep = "&" if "?" in url else "?"
        url = url + sep + urllib.parse.urlencode(params, doseq=True)
    parsed = urllib.parse.urlsplit(url)
    route = posixpath.normpath(urllib.parse.unquote(parsed.path))
    if re.fullmatch(r".*/api/v1/conversations/[^/]+", route, re.I):
        # Canvas can mark a conversation read on GET unless explicitly disabled.
        query = [(key, value) for key, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
                 if key not in {"auto_mark_as_read", "auto_mark_as_read[]"}]
        query.append(("auto_mark_as_read", "false"))
        url = parsed._replace(query=urllib.parse.urlencode(query)).geturl()
    headers = {"Authorization": f"Bearer {cfg['token']}", "User-Agent": UA}
    for attempt in range(4):
        try:
            with _request(url, headers) as resp:
                body = resp.read().decode("utf-8")
                return json.loads(body), resp.headers.get("Link", "")
        except urllib.error.HTTPError as e:
            if e.code in (403,) and "Rate Limit" in (e.reason or ""):
                time.sleep(2 * (attempt + 1))
                continue
            if e.code in (500, 502, 503, 504) and attempt < 3:
                time.sleep(2 * (attempt + 1))
                continue
            raise
    raise RuntimeError("Canvas API request exhausted its retries")


def api_get(cfg, path, params=None, paginate=True, max_pages=20):
    """GET with automatic Link-header pagination for list endpoints."""
    params = dict(params or {})
    data, link = api_raw(cfg, path, params)
    if not paginate or not isinstance(data, list):
        return data
    out = list(data)
    pages = 1
    while pages < max_pages:
        nxt = None
        for part in link.split(","):
            if 'rel="next"' in part:
                nxt = part[part.find("<") + 1:part.find(">")]
        if not nxt:
            break
        data, link = api_raw(cfg, nxt)
        out.extend(data)
        pages += 1
    return out


def api_get_safe(cfg, path, params=None, default=None):
    """GET that swallows 401/403/404 (tab hidden or feature disabled)."""
    try:
        return api_get(cfg, path, params)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            return default if default is not None else []
        raise


def download_url(url, dest, cfg):
    """Use bearer auth only at the Canvas origin. Signed URLs work without it."""
    same_origin = url_origin(url) == url_origin(cfg["base_url"])
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    headers = {"User-Agent": UA}
    if same_origin and not urllib.parse.urlsplit(url).query:
        headers["Authorization"] = f"Bearer {cfg['token']}"
    try:
        resp = _request(url, headers, timeout=300, allow_external=True)
    except urllib.error.HTTPError as error:
        if (not same_origin or "Authorization" in headers
                or url_origin(error.geturl()) != url_origin(cfg["base_url"])):
            raise
        headers["Authorization"] = f"Bearer {cfg['token']}"
        resp = _request(url, headers, timeout=300, allow_external=True)
    with resp, tmp.open("wb") as f:
        while chunk := resp.read(1 << 16):
            f.write(chunk)
    tmp.replace(dest)


# ------------------------------------------------------------ html -> md ----

class HTML2MD(HTMLParser):
    BLOCK_END = {"p", "div", "tr", "table", "ul", "ol", "blockquote", "pre",
                 "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = io.StringIO()
        self.href = None
        self.link_text = []
        self.skip = 0          # inside script/style
        self.pre = 0
        self.list_stack = []   # "ul" or "ol" counters
        self.in_cell = False

    def _w(self, s):
        if self.href is not None:
            self.link_text.append(s)
        else:
            self.out.write(s)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._w("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "p":
            self._w("\n\n")
        elif tag == "br":
            self._w("\n")
        elif tag in ("strong", "b"):
            self._w("**")
        elif tag in ("em", "i"):
            self._w("*")
        elif tag == "ul":
            self.list_stack.append("ul")
            self._w("\n")
        elif tag == "ol":
            self.list_stack.append(1)
            self._w("\n")
        elif tag == "li":
            depth = "  " * (len(self.list_stack) - 1)
            top = self.list_stack[-1] if self.list_stack else "ul"
            if top == "ul":
                self._w(f"\n{depth}- ")
            else:
                self._w(f"\n{depth}{top}. ")
                self.list_stack[-1] = top + 1
        elif tag == "a":
            self.href = a.get("href", "")
            self.link_text = []
        elif tag == "img":
            alt = a.get("alt") or "image"
            src = a.get("src", "")
            self._w(f"[{alt}]({src})" if src else f"({alt})")
        elif tag == "code" and not self.pre:
            self._w("`")
        elif tag == "pre":
            self.pre += 1
            self._w("\n\n```\n")
        elif tag == "blockquote":
            self._w("\n\n> ")
        elif tag == "hr":
            self._w("\n\n---\n\n")
        elif tag in ("td", "th"):
            self.in_cell = True
            self._w(" | ")
        elif tag == "tr":
            self._w("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("strong", "b"):
            self._w("**")
        elif tag in ("em", "i"):
            self._w("*")
        elif tag in ("ul", "ol"):
            if self.list_stack:
                self.list_stack.pop()
            self._w("\n")
        elif tag == "a":
            text = "".join(self.link_text).strip() or self.href or ""
            href = self.href or ""
            self.href = None
            if href and href != text:
                self.out.write(f"[{text}]({href})")
            else:
                self.out.write(text)
        elif tag == "code" and not self.pre:
            self._w("`")
        elif tag == "pre":
            self.pre = max(0, self.pre - 1)
            self._w("\n```\n\n")
        elif tag in ("td", "th"):
            self.in_cell = False
        elif tag in self.BLOCK_END:
            self._w("\n")

    def handle_data(self, data):
        if self.skip:
            return
        if self.pre:
            self._w(data)
        else:
            self._w(re.sub(r"[ \t]+", " ", data.replace("\xa0", " ")))

    def text(self):
        s = self.out.getvalue()
        s = re.sub(r"[ \t]+\n", "\n", s)
        s = re.sub(r"\n{3,}", "\n\n", s)
        return s.strip()


def html_to_md(html):
    if not html:
        return ""
    p = HTML2MD()
    try:
        p.feed(html)
        p.close()
        return p.text()
    except Exception:
        return re.sub(r"<[^>]+>", " ", unescape(html)).strip()


# ---------------------------------------------------------------- helpers ----

def sanitize(name, maxlen=80):
    name = unescape(name or "untitled")
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name).strip(" .-")
    name = re.sub(r"\s+", " ", name)
    return (name[:maxlen].strip(" .-")) or "untitled"


def localfmt(iso, with_time=True):
    """ISO8601 (usually Zulu) -> local machine time string."""
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
        return dt.strftime("%Y-%m-%d %H:%M" if with_time else "%Y-%m-%d")
    except Exception:
        return iso


def now_local():
    return datetime.now().astimezone()


def course_label(course):
    """Short label like 'DEMO 210 - Example Systems'."""
    code = course.get("course_code") or ""
    name = course.get("name") or code
    m = re.match(r"([A-Za-z]{2,5})[ _]?(\d{3})", code)
    short = f"{m.group(1).upper()} {m.group(2)}" if m else sanitize(code, 20)
    title = re.sub(r"^\d{4}\s*(Fall|Spring|Summer)?\s*", "", name).strip()
    title = sanitize(title, 60)
    if short and short.lower() not in title.lower():
        return f"{short} - {title}"
    return title or short


def write_md(path, content):
    """Write only when content changed. Returns True when (re)written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            if path.read_text(encoding="utf-8") == content:
                return False
        except Exception:
            pass
    path.write_text(content, encoding="utf-8")
    return True


def stamp():
    return now_local().strftime("%Y-%m-%d %H:%M")


# ------------------------------------------------------------------ sync ----

def pick_courses(cfg, term_filter, ids):
    courses = api_get(cfg, "courses", {
        "enrollment_state": "active", "per_page": 100,
        "include[]": ["term", "teachers", "syllabus_body"]})
    if ids:
        return [c for c in courses if c["id"] in ids]
    if term_filter and term_filter.lower() != "all":
        return [c for c in courses
                if term_filter.lower() in ((c.get("term") or {}).get("name", "").lower())]
    return courses


def item_key(kind, cid, iid):
    return f"{kind}:{cid}:{iid}"


def track(state, changes, key, fingerprint, change):
    """Record a change when the fingerprint for key differs from state."""
    old = state["items"].get(key)
    if old != fingerprint:
        changes.append(dict(change, new=(old is None)))
        state["items"][key] = fingerprint
        return True
    return False


def sync_course(cfg, course, root, state, changes, opts):
    cid = course["id"]
    label = course_label(course)
    cdir = root / label
    base = cfg["base_url"]
    teachers = ", ".join(t.get("display_name", "") for t in course.get("teachers", []) or [])

    # -- syllabus ---------------------------------------------------------
    syl = html_to_md(course.get("syllabus_body") or "")
    if syl:
        content = (f"# {label} - Syllabus\n\n"
                   f"> Synced from Canvas {stamp()}. Source: {base}/courses/{cid}/assignments/syllabus\n\n"
                   f"{syl}\n")
        if write_md(cdir / "syllabus.md", content):
            track(state, changes, item_key("syllabus", cid, "body"),
                  # Built-in hash() changes across processes and causes false updates.
                  hashlib.sha256(syl.encode("utf-8")).hexdigest()[:16],
                  {"course": label, "kind": "syllabus", "title": "Syllabus page updated",
                   "url": f"{base}/courses/{cid}/assignments/syllabus"})

    # -- assignments ------------------------------------------------------
    assignments = api_get_safe(cfg, f"courses/{cid}/assignments",
                               {"per_page": 100, "include[]": ["submission"]})
    a_rows = []
    for a in assignments:
        due = localfmt(a.get("due_at"))
        fp = f"{a.get('updated_at')}|{a.get('due_at')}"
        sub = a.get("submission") or {}
        status = sub.get("workflow_state", "unsubmitted")
        track(state, changes, item_key("assignment", cid, a["id"]), fp,
              {"course": label, "kind": "assignment", "title": a.get("name", "?"),
               "detail": f"due {due or 'no due date'}", "url": a.get("html_url", "")})
        a_rows.append((a.get("due_at") or "9999", a.get("name", "?"), due, a.get("points_possible"), status))
        body = html_to_md(a.get("description") or "")
        content = (f"# {a.get('name','?')}\n\n"
                   f"- Course: [[{label}]]\n"
                   f"- Due: {due or 'no due date'}\n"
                   f"- Points: {a.get('points_possible')}\n"
                   f"- Submission types: {', '.join(a.get('submission_types') or [])}\n"
                   f"- My status: {status}\n"
                   f"- Link: {a.get('html_url','')}\n"
                   f"- Synced: {stamp()}\n\n"
                   f"## Description\n\n{body or '(no description posted)'}\n")
        write_md(cdir / "assignments" / f"{sanitize(a.get('name','?'))}.md", content)

    # -- announcements ----------------------------------------------------
    anns = api_get_safe(cfg, f"courses/{cid}/discussion_topics",
                        {"only_announcements": "true", "per_page": 50})
    for t in anns:
        posted = localfmt(t.get("posted_at"), with_time=False) or "undated"
        fp = t.get("posted_at") or t.get("last_reply_at") or ""
        track(state, changes, item_key("announcement", cid, t["id"]), fp,
              {"course": label, "kind": "announcement", "title": t.get("title", "?"),
               "detail": f"posted {posted}", "url": t.get("html_url", "")})
        body = html_to_md(t.get("message") or "")
        content = (f"# {t.get('title','?')}\n\n"
                   f"- Course: [[{label}]]\n"
                   f"- Posted: {localfmt(t.get('posted_at'))} by {(t.get('author') or {}).get('display_name','?')}\n"
                   f"- Link: {t.get('html_url','')}\n"
                   f"- Synced: {stamp()}\n\n{body}\n")
        write_md(cdir / "announcements" / f"{posted} - {sanitize(t.get('title','?'), 60)}.md", content)

    # -- discussions ------------------------------------------------------
    discs = api_get_safe(cfg, f"courses/{cid}/discussion_topics", {"per_page": 50})
    for t in discs:
        if t.get("is_announcement"):
            continue
        fp = f"{t.get('posted_at')}|{t.get('last_reply_at')}"
        track(state, changes, item_key("discussion", cid, t["id"]), fp,
              {"course": label, "kind": "discussion", "title": t.get("title", "?"),
               "detail": "new or updated thread", "url": t.get("html_url", "")})
        body = html_to_md(t.get("message") or "")
        content = (f"# {t.get('title','?')}\n\n"
                   f"- Course: [[{label}]]\n"
                   f"- Posted: {localfmt(t.get('posted_at'))}\n"
                   f"- Replies: {t.get('discussion_subentry_count', 0)}\n"
                   f"- Link: {t.get('html_url','')}\n"
                   f"- Synced: {stamp()}\n\n{body}\n")
        write_md(cdir / "discussions" / f"{sanitize(t.get('title','?'), 60)}.md", content)

    # -- pages ------------------------------------------------------------
    pages = api_get_safe(cfg, f"courses/{cid}/pages", {"per_page": 100})
    for pg in pages:
        fp = pg.get("updated_at") or ""
        changed = track(state, changes, item_key("page", cid, pg.get("page_id", pg.get("url"))), fp,
                        {"course": label, "kind": "page", "title": pg.get("title", "?"),
                         "detail": "page updated", "url": pg.get("html_url", "")})
        target = cdir / "pages" / f"{sanitize(pg.get('title','?'), 60)}.md"
        if changed or not target.exists():
            full = api_get_safe(cfg, f"courses/{cid}/pages/{urllib.parse.quote(pg['url'])}", default={})
            body = html_to_md((full or {}).get("body") or "")
            content = (f"# {pg.get('title','?')}\n\n"
                       f"- Course: [[{label}]]\n"
                       f"- Updated: {localfmt(pg.get('updated_at'))}\n"
                       f"- Link: {pg.get('html_url','')}\n"
                       f"- Synced: {stamp()}\n\n{body}\n")
            write_md(target, content)

    # -- modules ----------------------------------------------------------
    modules = api_get_safe(cfg, f"courses/{cid}/modules", {"per_page": 100, "include[]": "items"})
    if modules:
        lines = [f"# {label} - Modules\n", f"> Synced {stamp()}\n"]
        for m in modules:
            lines.append(f"\n## {m.get('name','?')}\n")
            for it in m.get("items") or []:
                indent = "  " * max(0, it.get("indent", 0))
                title = it.get("title", "?")
                url = it.get("html_url", "")
                extra = ""
                if it.get("content_details", {}).get("due_at"):
                    extra = f" (due {localfmt(it['content_details']['due_at'])})"
                lines.append(f"{indent}- [{it.get('type','Item')}] [{title}]({url}){extra}")
        write_md(cdir / "modules.md", "\n".join(lines) + "\n")

    # -- quizzes ----------------------------------------------------------
    quizzes = api_get_safe(cfg, f"courses/{cid}/quizzes", {"per_page": 50})
    for q in quizzes:
        fp = f"{q.get('due_at')}|{q.get('updated_at') or ''}"
        track(state, changes, item_key("quiz", cid, q["id"]), fp,
              {"course": label, "kind": "quiz", "title": q.get("title", "?"),
               "detail": f"due {localfmt(q.get('due_at')) or 'no due date'}",
               "url": q.get("html_url", "")})

    # -- calendar events (course-scheduled events, not assignment dues) ---
    year = now_local().year
    events = api_get_safe(cfg, "calendar_events", {
        "type": "event", "context_codes[]": f"course_{cid}",
        "start_date": f"{year}-01-01", "end_date": f"{year + 1}-06-30", "per_page": 100})
    if events:
        lines = [f"# {label} - Course Calendar\n", f"> Synced {stamp()}\n"]
        for ev in sorted(events, key=lambda e: e.get("start_at") or ""):
            fp = f"{ev.get('start_at')}|{ev.get('updated_at') or ''}"
            track(state, changes, item_key("event", cid, ev["id"]), fp,
                  {"course": label, "kind": "event", "title": ev.get("title", "?"),
                   "detail": f"at {localfmt(ev.get('start_at'))}", "url": ev.get("html_url", "")})
            loc = ev.get("location_name") or ""
            lines.append(f"- {localfmt(ev.get('start_at'))} | {ev.get('title','?')}"
                         + (f" | {loc}" if loc else ""))
        write_md(cdir / "calendar.md", "\n".join(lines) + "\n")

    # -- files ------------------------------------------------------------
    files_note = ""
    if opts.files:
        folders = api_get_safe(cfg, f"courses/{cid}/folders", {"per_page": 100})
        fpath = {f["id"]: re.sub(r"^course files/?", "", f.get("full_name", "")) for f in folders}
        files = api_get_safe(cfg, f"courses/{cid}/files", {"per_page": 100})
        got, skipped = 0, 0
        for f in files:
            size_mb = (f.get("size") or 0) / 1e6
            if size_mb > opts.max_file_mb:
                skipped += 1
                continue
            rel = Path(sanitize(fpath.get(f.get("folder_id"), ""), 120)) / sanitize(f.get("display_name", "file"), 100)
            dest = cdir / "files" / rel
            fp = f"{f.get('updated_at')}|{f.get('size')}"
            key = item_key("file", cid, f["id"])
            if state["files"].get(key) == fp and dest.exists():
                continue
            try:
                download_url(f.get("url", ""), dest, cfg)
                state["files"][key] = fp
                changes.append({"course": label, "kind": "file", "title": f.get("display_name", "?"),
                                "detail": f"{size_mb:.1f} MB -> files/{rel.as_posix()}",
                                "url": f"{base}/courses/{cid}/files/{f['id']}", "new": True})
                got += 1
            except Exception as e:
                print(f"  ! file {f.get('display_name')}: {type(e).__name__}", file=sys.stderr)
        files_note = f"{got} downloaded, {skipped} skipped (> {opts.max_file_mb} MB)"

    # -- course overview note (folder note, same name as folder) ----------
    a_rows.sort()
    table = "\n".join(f"| {n} | {d or '-'} | {p if p is not None else '-'} | {s} |"
                      for _, n, d, p, s in a_rows) or "| (none yet) | | | |"
    overview = (f"# {label}\n\n"
                f"- Canvas: {base}/courses/{cid}\n"
                f"- Course code: {course.get('course_code','')}\n"
                f"- Term: {(course.get('term') or {}).get('name','')}\n"
                f"- Instructors: {teachers}\n"
                f"- Last synced: {stamp()}\n"
                + (f"- Files: {files_note}\n" if files_note else "")
                + f"\n## Assignments\n\n| Assignment | Due | Points | Status |\n|---|---|---|---|\n{table}\n"
                + f"\n## Folders\n\n[[syllabus]] is in this folder if the instructor posted one; "
                  f"also see announcements/, assignments/, discussions/, pages/, files/, "
                  f"[[modules]] and [[calendar]].\n")
    write_md(cdir / f"{label}.md", overview)
    print(f"  synced {label}: {len(assignments)} assignments, {len(anns)} announcements, "
          f"{len(pages)} pages" + (f", files: {files_note}" if files_note else ""),
          file=sys.stderr if opts.json else sys.stdout)


def sync_inbox(cfg, out_dir, state, changes):
    convs = api_get_safe(cfg, "conversations", {"per_page": 30})
    lines = [f"# Canvas Inbox\n", f"> Synced {stamp()}. Newest first. "
             f"Reply in Canvas: {cfg['base_url']}/conversations\n"]
    for c in convs[:20]:
        fp = f"{c.get('last_message_at')}|{c.get('message_count')}"
        track(state, changes, item_key("conversation", "self", c["id"]), fp,
              {"course": "Inbox", "kind": "message", "title": c.get("subject") or "(no subject)",
               "detail": f"from {', '.join(p.get('name','?') for p in c.get('participants',[])[:3])}",
               "url": f"{cfg['base_url']}/conversations/{c['id']}"})
        full = api_get_safe(cfg, f"conversations/{c['id']}",
                            {"auto_mark_as_read": "false"}, default={}) or {}
        lines.append(f"\n## {c.get('subject') or '(no subject)'}")
        lines.append(f"- Participants: {', '.join(p.get('name','?') for p in full.get('participants', []))}")
        lines.append(f"- Last message: {localfmt(c.get('last_message_at'))}"
                     f" | {'UNREAD' if c.get('workflow_state') == 'unread' else 'read'}\n")
        for m in (full.get("messages") or [])[:6]:
            author = next((p.get("name") for p in full.get("participants", [])
                           if p.get("id") == m.get("author_id")), "?")
            lines.append(f"**{author}** ({localfmt(m.get('created_at'))}):\n\n{m.get('body','').strip()}\n")
    write_md(out_dir / "inbox.md", "\n".join(lines) + "\n")
    return len(convs)


def write_digest(term_dir, changes, as_json=False):
    sync_dir = term_dir / "_sync"
    ts = stamp()
    if changes:
        by_kind = {}
        for ch in changes:
            by_kind.setdefault(ch["kind"], []).append(ch)
        lines = [f"# Canvas sync digest - {ts}\n"]
        for kind in ("announcement", "assignment", "quiz", "event", "message",
                     "file", "page", "discussion", "syllabus"):
            if kind not in by_kind:
                continue
            lines.append(f"\n## {kind.title()}s\n")
            for ch in by_kind[kind]:
                tag = "NEW" if ch.get("new") else "UPDATED"
                lines.append(f"- [{tag}] {ch['course']}: **{ch['title']}**"
                             + (f" ({ch.get('detail')})" if ch.get("detail") else "")
                             + (f" - {ch.get('url')}" if ch.get("url") else ""))
        digest = "\n".join(lines) + "\n"
    else:
        digest = f"# Canvas sync digest - {ts}\n\nNo changes since last sync.\n"
    write_md(sync_dir / "digest-latest.md", digest)
    log = sync_dir / "changelog.md"
    prev = log.read_text(encoding="utf-8") if log.exists() else "# Canvas changelog\n"
    entry = f"\n## {ts}\n\n" + ("\n".join(
        f"- [{'NEW' if c.get('new') else 'UPD'}] {c['kind']} | {c['course']} | {c['title']}"
        for c in changes) if changes else "- no changes") + "\n"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(prev + entry, encoding="utf-8")
    if as_json:
        print(json.dumps({"synced_at": ts, "changes": changes}, indent=1))
    else:
        print(f"\n{len(changes)} change(s). Digest: {sync_dir / 'digest-latest.md'}")


def cmd_sync(cfg, args):
    root = output_root(cfg)
    term_name = args.term or cfg.get("default_term") or "all"
    term_dir = root / sanitize(term_name)
    state = load_state()
    changes = []
    courses = pick_courses(cfg, term_name, args.course)
    if not courses:
        die(f"no active courses match term '{term_name}'")
    progress = sys.stderr if args.json else sys.stdout
    print(f"Syncing {len(courses)} course(s) for '{term_name}' into {term_dir}", file=progress)
    first_run = state.get("last_sync") is None
    for c in courses:
        sync_course(cfg, c, term_dir, state, changes, args)
    n = sync_inbox(cfg, root, state, changes)
    print(f"  synced inbox: {n} conversations", file=progress)
    if first_run and not args.json:
        print("  (first run: everything counts as NEW)")
    state["last_sync"] = stamp()
    save_state(state)
    write_digest(term_dir, changes, as_json=args.json)


# ------------------------------------------------------------ small cmds ----

def cmd_profile(cfg, args):
    p = api_get(cfg, "users/self/profile")
    print(f"{p.get('name')} <{p.get('primary_email')}>  id={p.get('id')}")
    print(f"ICS calendar feed: {(p.get('calendar') or {}).get('ics','?')}")


def cmd_courses(cfg, args):
    term = None if args.all else (args.term or cfg["default_term"])
    for c in pick_courses(cfg, term or "all", None):
        t = (c.get("term") or {}).get("name", "?")
        print(f"{c['id']:>9}  {course_label(c)}  [{t}]")


def cmd_todo(cfg, args):
    items = api_get(cfg, "users/self/todo", {"per_page": 50})
    if not items:
        print("Nothing on the Canvas to-do list.")
    for it in items:
        a = it.get("assignment") or {}
        print(f"- [{it.get('context_name','?')}] {a.get('name','?')} "
              f"due {localfmt(a.get('due_at')) or '?'}  {a.get('html_url','')}")


def cmd_upcoming(cfg, args):
    items = api_get(cfg, "users/self/upcoming_events", {"per_page": 50})
    if not items:
        print("No upcoming Canvas events.")
    for it in items:
        when = localfmt(it.get("start_at") or (it.get("assignment") or {}).get("due_at"))
        print(f"- {when}  {it.get('title','?')}  ({it.get('context_name','') or ''})")


def due_assignments(cfg, days, term=None):
    now = now_local()
    horizon = now + timedelta(days=max(1, days))
    courses = pick_courses(cfg, term or cfg["default_term"], None)
    rows = []
    for c in courses:
        for a in api_get_safe(cfg, f"courses/{c['id']}/assignments",
                              {"per_page": 100, "include[]": ["submission"]}):
            due = a.get("due_at")
            if not isinstance(due, str):
                continue
            try:
                dt = datetime.fromisoformat(due.replace("Z", "+00:00")).astimezone()
            except ValueError:
                continue
            if now <= dt <= horizon:
                rows.append((dt, {"due": due, "course": course_label(c), "assignment": a.get("name"),
                                  "status": (a.get("submission") or {}).get("workflow_state", "unsubmitted"),
                                  "url": a.get("html_url")}))
    return [row for _, row in sorted(rows, key=lambda item: item[0])]


def cmd_due(cfg, args):
    rows = due_assignments(cfg, args.days, args.term)
    for row in rows:
        due = localfmt(row["due"])
        name = row["assignment"] or "?"
        print(f"- {due}  [{row['course']}] {name}  ({row['status']})")
    if not rows:
        print("No upcoming due dates found.")


def cmd_ics(cfg, args):
    p = api_get(cfg, "users/self/profile")
    print((p.get("calendar") or {}).get("ics", ""))


def main():
    ap = argparse.ArgumentParser(prog="canvas", description="Canvas LMS sync CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("profile", help="who am I + ICS feed URL")
    p = sub.add_parser("courses", help="list active courses")
    p.add_argument("--all", action="store_true", help="all terms, not just the default term")
    p.add_argument("--term")
    p = sub.add_parser("sync", help="sync courses into the output directory")
    p.add_argument("--term", help="term name filter (default from config); 'all' for everything")
    p.add_argument("--course", type=int, action="append", help="specific course id (repeatable)")
    p.add_argument("--no-files", dest="files", action="store_false", help="skip file downloads")
    p.add_argument("--max-file-mb", type=float, default=50.0)
    p.add_argument("--json", action="store_true", help="print the change digest as JSON")
    sub.add_parser("todo", help="Canvas to-do list")
    sub.add_parser("upcoming", help="upcoming events and due dates")
    p = sub.add_parser("due", help="upcoming assignment due dates by course")
    p.add_argument("--days", type=int, default=14, help="days ahead (default: 14, minimum: 1)")
    p.add_argument("--term")
    sub.add_parser("ics", help="print personal ICS calendar feed URL")
    args = ap.parse_args()
    cfg = load_config()
    {"profile": cmd_profile, "courses": cmd_courses, "sync": cmd_sync,
     "todo": cmd_todo, "upcoming": cmd_upcoming, "due": cmd_due,
     "ics": cmd_ics}[args.cmd](cfg, args)


if __name__ == "__main__":
    main()
