# canvas-mcp

Sync a Canvas LMS account into local markdown, and let an AI assistant read that coursework. The assistant cannot submit, post, or message.

![Python](https://img.shields.io/badge/python-3.12-blue) ![License](https://img.shields.io/badge/license-MIT-green)

## What it does

- Downloads active courses into a folder of markdown: syllabus, assignments, announcements, discussions, pages, modules, calendar, and optional files.
- Writes an inbox note and a digest of what changed since the last sync. `sync --json` puts the digest on stdout and progress on stderr.
- Serves the same reads as an MCP server so a client can ask "what is due?" without a browser.
- Takes the Canvas token from `CANVAS_TOKEN` or the OS keychain. A token in a config file is ignored.
- Uses only the Python standard library. No pip install for the tool itself.

## Why I built it

I keep class notes in markdown, and I wanted an assistant to answer questions from the same courses I see in Canvas. I did not want that assistant to turn in work or message anyone as me. The CLI does the sync. The MCP server is a separate door that only issues HTTP GET.

I directed the design and the controls. Grok helped prepare this export in Cursor, and Codex reviewed it. An MCP client can query coursework through the server, and an assistant with local file access can read the CLI's digest.

## How I build with AI

In general I don't build with one coding assistant. I combine and orchestrate several: Claude Code, Codex, Gemini through Antigravity, Grok, and local Qwen models. Not every tool works on every project. On this one:

- Claude and Codex are also the tool's users. Their watchers read the CLI's `sync --json` digest, so the output format was designed for an agent to parse.
- Grok prepared this portfolio export in Cursor.
- Codex reviewed the export from a different provider. Its review found that Canvas marks conversations read on a GET, kept the bearer token on the configured HTTPS origin, replaced signed download URLs in digests and unified `--days` across the CLI and the MCP tool. Tests grew from 30 to 37 methods.
- Claude Code orchestrated the export and screened it for leaks, with me directing and approving.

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
| `canvas_mcp.py` | MCP server over stdio or a local HTTP JSON-RPC endpoint on `127.0.0.1` |
| `~/.config/canvas-mcp/config.json` | Optional base URL, term name, and output directory. Any `token` key is ignored |
| `~/.config/canvas-mcp/state.json` | Fingerprints of items this machine has already seen |
| Output directory | `inbox.md`, course notes, and `<term>/_sync/digest-latest.md` |

## How it works

The shared HTTP client creates requests with a URL and headers only, so outbound Canvas requests use GET. Each MCP tool advertises `readOnlyHint: true`. A unit test checks the request construction. The inbox request explicitly turns off Canvas's automatic mark-as-read behavior.

The token is not stored in this repo. `CANVAS_TOKEN` wins if it is set. Otherwise the CLI reads the OS keychain (Windows Credential Manager, macOS `security`, or Linux `secret-tool`) for service `canvas-mcp` and account `canvas`. If a config file contains a `token` key, the program warns and does not use it. Prefer the keychain so the token is not sitting in an MCP client config either.

Set a Canvas base URL in `CANVAS_BASE_URL` or the config file. Use HTTPS, such as `https://canvas.example.edu`. HTTP base URLs are accepted on loopback for local development.

Notes go to `CANVAS_OUTPUT_DIR`, or to `output_dir` in the config file, or to `./canvas-out`. The layout is `<output>/<term>/<course>/...` plus `inbox.md` at the output root.

The client sends the Canvas bearer only to the configured origin. API pagination and redirects stay on that origin. File downloads can follow redirects to external storage without the bearer. Links in the digest use Canvas course file pages in place of signed download URLs.

`canvas due --days N` and the MCP tool `canvas_due` use the same assignment window. The default is 14 days, with a minimum of one day.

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

`./canvas-out` is gitignored. If you pick another output directory, do not commit it. By default, `canvas sync` skips files that Canvas reports are over 50 MB. Pass `--no-files` to skip downloads.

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

Local HTTP accepts JSON-RPC POSTs. The default port is 8799. The review ran `python canvas_mcp.py --http --port 18799` with a temporary `CANVAS_MCP_SECRET`. An `initialize` POST returned HTTP 200 with the correct bearer and HTTP 401 without it. The process was then stopped.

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

Python 3.12.10, verified during review:

```text
37 tests passed.
```

The tests mock Canvas with fictional courses and people. They cover token lookup, pagination, file download authentication, sync and change detection, the CLI due window, GET request construction, and MCP tool annotations.

## Project status and limitations

This is a personal study tool distributed as Python source.

- `canvas_get` can request API v1 paths with your token's access, including grades and inbox text. Canvas can record activity or have other server-side effects when it handles a GET. Connect only clients you trust.
- `canvas ics` and `canvas profile` print a personal calendar URL from Canvas. Treat that URL like a secret. Do not commit it.
- Sync writes assignment text, announcements, and inbox messages to disk.
- The first sync marks every item as new.
- HTTP mode is localhost only and handles JSON-RPC POSTs. Clients requiring SSE streams or MCP sessions should use stdio if they support it.
- No live Canvas requests were made in this export or review. macOS and Linux keychain paths are untested. The review used mocked credentials on Windows.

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
    test_cli.py
    test_config.py
    test_html.py
    test_mcp.py
    test_readonly.py
    test_sync.py
```
