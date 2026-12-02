# Reflection

## Skills applied

- Python standard-library HTTP: GET, `Link` header pagination, and retries on rate limits and 5xx responses.
- A small HTML-to-Markdown converter for syllabus and assignment text.
- MCP over stdio (JSON-RPC `initialize`, `tools/list`, `tools/call`) with `readOnlyHint` on every tool, plus an optional localhost HTTP transport.
- Secret handling: `CANVAS_TOKEN` or the OS keychain (Windows Credential Manager, macOS Keychain, Linux `secret-tool`). A token key in JSON is ignored.
- I used `unittest` with fictional API responses to check sync and the agent tools without contacting Canvas.
- An AST check that the HTTP client cannot grow a POST, PUT, PATCH, or DELETE without a test failing.
- I used the tool list and the shared GET client to limit what the agent can request.

## What I learned

- A JSON config next to a CLI is an easy place to put an API token, and it is the wrong place once the code is in a git repo. The token now comes from the environment or the OS keychain, and a leftover `token` key in the file is ignored on purpose.
- Hardcoding one school's hostname, and writing notes into a personal folder layout, made the tool impossible to share. Both are settings now. The example base URL is `https://canvas.example.edu`. The default output directory is `./canvas-out`.
- Python's built-in `hash()` is salted per process, so it cannot be a change fingerprint. A note in `canvas.py` records that using it made the syllabus look updated on every sync. Fingerprints are SHA-256 or Canvas timestamps. The tests sync the same fictional payload twice and expect the second digest to be empty.
- File downloads taught me to track where a credential goes. A signed storage link can authorize its own download. The Canvas bearer now stays on the configured Canvas origin.
- I started by checking that the agent only issued GETs. The review found that Canvas can mark a conversation read on GET, so the inbox code now turns that behavior off explicitly.
- I had two ways to answer "what's due?" The CLI accepted a days flag but ignored it. Both paths now use the same filter, and the test checks a due date at the edge of the window.

## Real-world use and career relevance

When I put an assistant next to a school system, I want it to answer questions about coursework while leaving assignments, posts, and messages to me. In a security review of an internal agent, I would check both which requests the client can send and how the system responds to them.

The token rules map to how I want secrets handled at work. A credential does not go in the repo, in a sample config, or in a client JSON file if the OS keychain can hold it. The MCP example in the README uses placeholders. The tests refuse to read a real keychain unless a test turns that lookup back on under a mock.

The sync pulls a paginated API, normalizes HTML to markdown, and keeps fingerprints so the next run can report changes. The assistant gets the digest through local file access or coursework through the MCP tools. The HTTP client holds the Canvas bearer.

I would reuse this pattern for any agent that needs to see a system of record (tickets, coursework, a CMDB) where a mistaken POST would matter.
