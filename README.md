# canvas-mcp

Sync a Canvas LMS account into local markdown, and let an AI assistant read that coursework. The assistant cannot submit, post, or message.

![Python](https://img.shields.io/badge/python-3.12-blue) ![License](https://img.shields.io/badge/license-MIT-green)

## What it does

- Downloads active courses into a folder of markdown: syllabus, assignments, announcements, discussions, pages, modules, calendar, and optional files.
- Writes an inbox note and a digest of what changed since the last sync (`sync --json` for an assistant).
- Serves the same reads as an MCP server so a client can ask "what is due?" without a browser.
- Takes the Canvas token from `CANVAS_TOKEN` or the OS keychain. A token in a config file is ignored.
- Uses only the Python standard library. No pip install for the tool itself.

## Why I built it

I keep class notes in markdown, and I wanted an assistant to answer questions from the same courses I see in Canvas. I did not want that assistant to turn in work or message anyone as me. The CLI does the sync. The MCP server is a separate door that only issues HTTP GET.

AI coding assistants helped build this. This portfolio pass was done in Cursor. I directed the design and the controls. Claude Code and Codex are clients I point at the read-only server: they can read the digest, and this repo gives them no write call.

## Architecture

```mermaid
flowchart LR
  Assistant[MCP client] --> Server[canvas_mcp.py]
  CLI[canvas.py commands] --> Http[GET-only HTTP client]
  Server --> Http
  Http --> Canvas[Canvas LMS]
  CLI --> Notes[Local markdown]
  Secret[CANVAS_TOKEN or OS keychain] --> Http
```

| Piece | Role |
| --- | --- |
| `canvas.py` | CLI (`profile`, `courses`, `sync`, `todo`, `upcoming`, `due`, `ics`) and the only Canvas HTTP client |
| `canvas_mcp.py` | MCP server over stdio, or HTTP on `127.0.0.1` |
| `~/.config/canvas-mcp/config.json` | Optional base URL, term name, and output directory. Any `token` key is ignored |
| `~/.config/canvas-mcp/state.json` | Fingerprints of items this machine has already seen |
| Output directory | Markdown notes, `inbox.md`, and `_sync/digest-latest.md` |

## How it works

Read-only is a security control, not a missing feature. Every Canvas call is an HTTP GET: `urllib.request.Request` is built with a URL and headers, and never with a body or a method. There is no tool that submits an assignment, posts a discussion, sends a message, or edits a grade. Each MCP tool is marked `readOnlyHint: true`. `canvas_get` is an escape hatch for any API v1 path, and it is still a GET. A unit test walks the AST so a later edit cannot add a POST by accident.

The token is not stored in this repo. `CANVAS_TOKEN` wins if it is set. Otherwise the CLI reads the OS keychain (Windows Credential Manager, macOS `security`, or Linux `secret-tool`) for service `canvas-mcp` and account `canvas`. If a config file contains a `token` key, the program warns and does not use it. Prefer the keychain so the token is not sitting in an MCP client config either.

`CANVAS_BASE_URL` is required. Nothing in the code defaults to a particular school. Example: `https://canvas.example.edu`.

Notes go to `CANVAS_OUTPUT_DIR`, or to `output_dir` in the config file, or to `./canvas-out`. The layout is `<output>/<term>/<course>/...` plus `inbox.md` at the output root.

File downloads try a presigned URL without an `Authorization` header, because object storage rejects a presigned URL that also carries a bearer token. If that request fails, the client retries once with the header.

Change detection uses SHA-256 or the timestamps Canvas sends. It does not use Python's built-in `hash()`, which is salted per process and would mark the syllabus as new on every run.

The optional HTTP transport binds to `127.0.0.1` and requires `CANVAS_MCP_SECRET`. Prefer stdio. A path-segment form (`/mcp/<secret>`) exists for clients that cannot set a header. That form can land in client logs, so use the bearer header when you can.

## Quickstart

Tested with Python 3.12.10 on Windows. No packages to install.

These commands work with no Canvas account. I ran all three from this folder:

```bash
python canvas.py --help
python canvas.py sync --help
python -m unittest discover -s tests -v
```

Stdio check, also run here (prints one JSON-RPC initialize result and exits):

```bash
python -c "import json,sys,subprocess; msg={'jsonrpc':'2.0','id':1,'method':'initialize','params':{}}; p=subprocess.run([sys.executable,'canvas_mcp.py'], input=json.dumps(msg)+'\n', text=True, capture_output=True); print(p.stdout)"
```

A live sync needs your own Canvas token and base URL. I did not run one while packaging this repo. The unit tests replay fictional API responses instead.

PowerShell, token in the environment:

```powershell
$env:CANVAS_BASE_URL = "https://canvas.example.edu"
$env:CANVAS_TOKEN = "replace-me"
$env:CANVAS_OUTPUT_DIR = "./canvas-out"
python canvas.py sync --no-files
python canvas.py due
```

Or store the token in the OS keychain and leave `CANVAS_TOKEN` unset. These commands prompt so the secret is not in shell history:

```bash
# Windows
cmdkey /generic:canvas-mcp /user:canvas /pass

# macOS
security add-generic-password -s canvas-mcp -a canvas

# Linux
secret-tool store --label="Canvas LMS" service canvas-mcp account canvas
```

On this machine, with no credential stored under that name, the Windows lookup returned an empty string and did not raise.

`./canvas-out` is gitignored. If you pick another output directory, do not commit it. `canvas sync` downloads files up to 50 MB each unless you pass `--no-files`.

Config file (optional, no token), at `~/.config/canvas-mcp/config.json`:

```json
{
  "base_url": "https://canvas.example.edu",
  "default_term": "Example Term",
  "output_dir": "./canvas-out"
}
```

Environment variables override the file: `CANVAS_BASE_URL`, `CANVAS_TOKEN`, `CANVAS_OUTPUT_DIR`, `CANVAS_DEFAULT_TERM`. `CANVAS_DISABLE_KEYCHAIN=1` skips the keychain. The tests set that so they cannot read a real credential. This program does not load a `.env` file. `.env.example` only lists the names.

### MCP client config

Stdio is the one to use. Placeholders only:

```json
{
  "mcpServers": {
    "canvas": {
      "command": "python",
      "args": ["/path/to/canvas-mcp/canvas_mcp.py"],
      "env": {
        "CANVAS_BASE_URL": "https://canvas.example.edu",
        "CANVAS_TOKEN": "replace-me",
        "CANVAS_OUTPUT_DIR": "./canvas-out"
      }
    }
  }
}
```

Omit `CANVAS_TOKEN` when the keychain holds it. Then the client config does not contain the token.

Local HTTP, if a client cannot speak stdio. Default port is 8799. During packaging I started `python canvas_mcp.py --http --port 18799` with `CANVAS_MCP_SECRET` set, posted `initialize` with `Authorization: Bearer <secret>`, and got HTTP 200 plus the server info JSON. The same POST with no header returned HTTP 401 and `{"error":"unauthorized"}`. I then stopped the process.

```powershell
# set CANVAS_BASE_URL and the token or keychain first
$env:CANVAS_MCP_SECRET = "replace-me"
python canvas_mcp.py --http --port 8799
```

Clients send `Authorization: Bearer <CANVAS_MCP_SECRET>` to `http://127.0.0.1:8799/mcp`.

Tools: `canvas_profile`, `canvas_courses`, `canvas_todo`, `canvas_upcoming`, `canvas_due`, `canvas_assignments`, `canvas_announcements`, `canvas_grades`, `canvas_get`.

## Tests

From the repo root:

```bash
python -m unittest discover -s tests -v
```

Python 3.12.10, last run during packaging:

```text
Ran 30 tests in 0.329s

OK
```

The tests mock Canvas. They use fictional courses and people. They check token precedence (env, then keychain, never the config file), pagination, the presigned-download header rule, a full sync into a temp directory, a second sync with no changes, MCP `readOnlyHint`, and that every `Request(...)` in `canvas.py` is a GET.

## Project status and limitations

This is a personal study tool. It is not a published Canvas app and it is not on PyPI. It works on your machine, with your token.

- The MCP server can read anything the token can read, including grades and inbox text. `canvas_get` widens that to any v1 path. It still cannot change Canvas. Do not point an untrusted client at it.
- `canvas ics` prints a personal calendar URL from Canvas. Treat that URL like a secret. Do not commit it.
- Sync writes assignment text, announcements, and inbox messages to disk.
- `canvas due --days` is accepted and not applied. The command uses Canvas's upcoming bucket. The MCP tool `canvas_due` does honor `days`.
- The first sync marks every item as new.
- HTTP mode is localhost only. Stdio does not need `CANVAS_MCP_SECRET`.
- I did not run a sync against a live Canvas account in this packaging pass.

## Repo layout

```text
canvas-mcp/
  README.md
  REFLECTION.md
  LICENSE
  .env.example
  .gitignore
  .gitattributes
  canvas.py
  canvas_mcp.py
  canvas
  canvas.ps1
  tests/
    fake_canvas.py
    support.py
    test_api.py
    test_config.py
    test_html.py
    test_mcp.py
    test_readonly.py
    test_sync.py
```
