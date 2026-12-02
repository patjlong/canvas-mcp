# Reflection

## Skills applied

- Python standard-library HTTP: GET, `Link` header pagination, and retries on rate limits and 5xx responses.
- A small HTML-to-Markdown converter for syllabus and assignment text.
- MCP over stdio (JSON-RPC `initialize`, `tools/list`, `tools/call`) with `readOnlyHint` on every tool, plus an optional localhost HTTP transport.
- Secret handling: `CANVAS_TOKEN` or the OS keychain (Windows Credential Manager, macOS Keychain, Linux `secret-tool`). A token key in JSON is ignored.
- `unittest` with a fake Canvas API, so the suite never calls the network and never uses a real course.
- An AST check that the HTTP client cannot grow a POST, PUT, PATCH, or DELETE without a test failing.
- Least privilege for an agent: the tool list is the permission boundary.

## What I learned

- A JSON config next to a CLI is an easy place to put an API token, and it is the wrong place once the code is in a git repo. The token now comes from the environment or the OS keychain, and a leftover `token` key in the file is ignored on purpose.
- Hardcoding one school's hostname, and writing notes into a personal folder layout, made the tool impossible to share. Both are settings now. The example base URL is `https://canvas.example.edu`. The default output directory is `./canvas-out`.
- Python's built-in `hash()` is salted per process, so it cannot be a change fingerprint. A note in `canvas.py` records that using it made the syllabus look updated on every sync. Fingerprints are SHA-256 or Canvas timestamps. The tests sync the same fictional payload twice and expect the second digest to be empty.
- Presigned file URLs and an `Authorization` header fight each other. The download path tries the presigned URL alone, then retries with the bearer token only if that fails.
- I treated "we simply will not add write tools" as enough. It is not, because `canvas_get` can request any v1 path. The control that holds is the HTTP verb. I locked that with a test instead of trusting a comment.
- `canvas due --days` looks like it filters a window and does not. I left the behavior and wrote it down, in the help path and in the README, rather than pretending the flag works. The MCP tool is the one that honors `days`.

## Real-world use and career relevance

This is the same shape as giving a chatbot a read-only database role. The agent can look up coursework. It cannot act as the student. That split is what I want when I put an assistant next to school systems, and it is the same split I would argue for in a security review of an internal agent: name the calls it can make, and make every other call impossible in the client, not merely discouraged in a prompt.

The token rules map to how I want secrets handled at work. A credential does not go in the repo, in a sample config, or in a client JSON file if the OS keychain can hold it. The MCP example in the README uses placeholders. The tests refuse to read a real keychain unless a test turns that lookup back on under a mock.

The sync side is plain data engineering: pull a paginated API, normalize HTML to markdown, and keep a local fingerprint so the next run reports a diff. The digest is the contract between the deterministic job and the assistant that decides what to do with the changes. The assistant never gets the write token.

I would reuse this pattern for any agent that needs to see a system of record (tickets, coursework, a CMDB) where a mistaken POST would matter.
