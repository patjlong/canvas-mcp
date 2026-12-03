# Reflection

## Why I built it

I keep class notes in markdown and wanted an assistant that answers from the same Canvas courses I see, while leaving submissions, posts, and messages strictly to me. I needed at least three syncs a day plus visibility into what class covers and what to bring. On 25 August 2026 I chose a single-file Python standard-library CLI so it runs with zero installs on Python 3.12 and Python 3.9, with Claude and Codex watchers reading `sync --json`. Later I added a read-only MCP server over that HTTP client so clients can check due dates without holding my token.

I still sync coursework this way. From 28 November to 1 December 2026, Codex runs logged Canvas 401 errors (it is unclear from logs whether it was this tool's token) and fell back to a signed-in browser and saved records.

## What went wrong and what I did

Python's built-in `hash()` is salted per process, so the watcher reported "Syllabus page updated" for three courses four runs in a row with no edits. On 26 August 2026 we moved syllabus hashing to SHA-1 outside the timestamp header; the first sync updated stored fingerprints, and the next run stayed quiet.

Fixes held outside git disappeared. Git only had the 25 August version, so a 12 October 2026 reconcile restored that file and quarantined the newer copy for manual comparison. The `hash()` bug returned, generating 780 false lines until 19 November 2026 when the live script switched to SHA-256. August fixes for hidden module files (verified by MD5 against two hand-fetched PDFs) and `--days` were lost too. In this export, Codex's review unified `--days` across the CLI and MCP tool with an edge-of-window test, while the live script still queries Canvas's ~7-day `upcoming` bucket.

HTTP GET also proved not purely read-only. The first export treated "GET only" as the security boundary. Codex's review caught that Canvas marks conversations read on GET, so it added `auto_mark_as_read=false`, kept the bearer token on the configured HTTPS origin (stripping it on external redirects), swapped signed download URLs in digests for course file pages, and validated `canvas_get` paths. Tests grew from 30 to 37 passing methods, including an AST check blocking write verbs.

## How I keep AI-written code honest

Grok prepared this export in Cursor, and Codex reviewed it against fictional Canvas payloads (no live Canvas calls ran, and macOS/Linux keychains are untested). Before sharing, I made the hardcoded school host and personal folder layout configurable and locked tokens to `CANVAS_TOKEN` or the OS keychain, ignoring any config `token` key. Separately, after asking Claude Code to "upload" lab files in Canvas, it also clicked Submit, reinforcing why this server stays GET-only and agents stop before irreversible clicks.

As a business information systems student without a computer science degree, I am not a deeply technical person. I understand Python code, read API schemas, and sketch sync flows with UML diagrams, though AI generated most of this code without me writing or checking every line.

## What I'd do differently

A fix only counts once it lands in the single copy every machine runs, and a long-lived token returning 401 should alert immediately.

## Skills applied

- Python standard-library HTTP: GET, `Link` header pagination, and retries on rate limits and 5xx responses.
- A small HTML-to-Markdown converter for syllabus and assignment text.
- MCP over stdio (JSON-RPC `initialize`, `tools/list`, `tools/call`) with `readOnlyHint` on every tool, plus an optional localhost HTTP transport.
- Secret handling: `CANVAS_TOKEN` or the OS keychain (Windows Credential Manager, macOS Keychain, Linux `secret-tool`). A token key in JSON is ignored.
- I used `unittest` with fictional API responses to check sync and the agent tools without contacting Canvas.
- An AST check that the HTTP client cannot grow a POST, PUT, PATCH, or DELETE without a test failing.
- I used the tool list and the shared GET client to limit what the agent can request.
