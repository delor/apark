# pi session-store capture findings

Captured 2026-07-29 with `pi` 0.82.1 (provider `openai-codex`, model `gpt-5.5`,
auto-selected — it was the only authenticated provider in `~/.pi/agent/auth.json`).

Commands:
```
mkdir -p /tmp/pi-capture && cd /tmp/pi-capture
zsh -ic 'pi -p "Reply with exactly: OK"'
zsh -ic 'pi -p "Reply with exactly: OK" --name "capture test title"'
```

Two runs were captured on purpose: the first with no `--name`, the second with
`--name` set, so the fixture exercises both "no title" and "has title" code
paths without guessing at the shape from docs alone.

## Directory (dir-name mangling)

Store root: `~/.pi/agent/sessions/`. Below it, one directory per project cwd,
named by mangling the absolute cwd path:

```
mangled = "--" + cwd.strip("/").replace("/", "-") + "--"
```

Verified against two real (independently created) directories:
- `/tmp/pi-capture`        -> `--tmp-pi-capture--`
- `/home/bartlomiejp`      -> `--home-bartlomiejp--`

Note this is **wrapped** in a literal `--` on both ends, and internal path
separators become single `-` (an existing hyphen inside a path segment, e.g.
the one in `pi-capture`, is left alone — it's not distinguishable from a
mangled separator, there's no escaping). This is a different scheme from
`ClaudeHarness`'s (`/tmp/proj` -> `-tmp-proj`: single leading dash, no
wrapping) — do not reuse Claude's glob pattern verbatim.

The directory is created eagerly on process start, before any model call —
confirmed by an earlier failed capture attempt (missing provider auth) that
still produced an empty mangled directory with zero files inside.

## Session filename

Pattern: `<timestamp>_<id>.jsonl`, where `<timestamp>` is the session's ISO
timestamp with every `:` and `.` replaced by `-` (source:
`dist/core/session-manager.js`, `newSession()`: ``timestamp.replace(/[:.]/g, "-")``
then ``` `${fileTimestamp}_${this.sessionId}.jsonl` ```).

Example: `2026-07-29T18-56-08-379Z_019faf3b-eebb-7c91-a2eb-b11b18188541.jsonl`

**The basename is NOT the session id** (unlike Claude, where the whole
basename minus `.jsonl` is the id). The id is the substring after the first
`_`; splitting the extensionless basename on the first `_` cleanly separates
timestamp from id, because neither the timestamp (colons/dots already
replaced) nor a pi session id (a UUIDv7, hyphens only) ever contains `_`.
The id is also present verbatim as the `id` field on the first (`type:
"session"`) line, so it's self-describing — glob by `*_<id>.jsonl` to find a
specific session, no need to parse the timestamp.

## JSONL shape (one JSON object per line, newline-delimited)

Line 1, always present, `type: "session"` — the header:
```json
{"type":"session","version":3,"id":"019faf3b-eebb-7c91-a2eb-b11b18188541","timestamp":"2026-07-29T18:56:08.379Z","cwd":"/tmp/pi-capture"}
```
- `id` — the session id (matches the filename suffix).
- `cwd` — absolute working directory the session was started from.
- No git branch, no PR info anywhere in the file. `resolveGitBranchSync`/
  `resolveGitBranchAsync` exist only in `footer-data-provider.js` (TUI status
  line) and are never persisted to the session file — apark's own
  `current_git_branch(cwd)` live-lookup (already used for Claude/Codex too)
  is the only source of branch info for pi sessions.

Optional `type: "session_info"` line — only present if `--name`/`-n` was
passed at start (or set later via a rename), carries the display name:
```json
{"type":"session_info","id":"1cb54741","parentId":null,"timestamp":"2026-07-29T18:57:21.033Z","name":"capture test title"}
```
Per pi's own `getSessionName()`, only the **most recent** `session_info`
entry counts, and an empty `name` explicitly clears the title (does not fall
back to an earlier name) — the adapter should overwrite its running `title`
on every `session_info` line seen (last one wins), not just set-if-absent.

Repeated `type: "message"` lines carry the conversation:
```json
{"type":"message","id":"5ce46387","parentId":"5a14482b","timestamp":"...","message":{"role":"user","content":[{"type":"text","text":"Reply with exactly: OK"}],"timestamp":1785351368397}}
```
- `message.role` — `"user"` or `"assistant"`.
- `message.content` — array of content blocks; captured runs only produced
  `{"type":"text","text":"..."}` blocks.
- The **last prompt** is the `text` of the last `role:"user"` message line
  (last one wins, same overwrite-on-each-sighting approach as title).

Assistant messages additionally carry `provider`/`model`/`usage`/`api`/
`stopReason`/`responseId` — none of that maps to any apark metadata field,
so the adapter ignores it.

There is no AI-generated/auto-summarized title anywhere in the codebase
(grepped `dist/core`, `dist/cli`, `dist/modes` for `aiTitle`/`autoTitle`/
`generateTitle` — no hits) — title only ever comes from an explicit
`session_info` name.

## Field -> apark metadata mapping

| apark field   | source                                                              |
|---------------|----------------------------------------------------------------------|
| `cwd`         | `type:"session"` line's `cwd`                                       |
| `project`     | `basename(cwd.rstrip("/"))`                                          |
| `title`       | most recent `type:"session_info"` line's `name` (absent if never set)|
| `last_prompt` | last `type:"message"` line with `message.role == "user"`, its text  |
| `git_branch`  | not in the file; left to apark's live `current_git_branch()` fallback|
| `pr_number`/`pr_url` | not present in pi's format at all                             |

## Fixture files

`--tmp-pi-capture--/2026-07-29T18-56-08-379Z_019faf3b-eebb-7c91-a2eb-b11b18188541.jsonl`
— no `--name` given: no `session_info` line, so no title.

`--tmp-pi-capture--/2026-07-29T18-57-21-032Z_019faf3d-0a88-75be-beb8-9908cef3bd1a.jsonl`
— started with `--name "capture test title"`: has a `session_info` line.

Both were captured from the throwaway `/tmp/pi-capture` directory; nothing
personal leaked into either file (no usernames, hostnames, or paths outside
`/tmp/pi-capture`), so both are committed byte-for-byte as retrieved.
