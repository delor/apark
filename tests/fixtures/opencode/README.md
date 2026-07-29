# opencode session-store capture findings

Captured 2026-07-29 with `opencode` 1.18.9 (`~/.opencode/bin/opencode`, one
authenticated provider — the user had just logged in). This README is the
durable, committed record of that capture (the full raw transcript of every
command run during capture was local scratch work and isn't checked in).

Command:
```
mkdir -p /tmp/opencode-capture && cd /tmp/opencode-capture
opencode run "Reply with exactly: OK"
```

Unlike Claude/pi (JSONL files under a mangled-cwd directory tree), opencode
persists everything in a single SQLite database — same overall shape as
`CodexHarness`, but a **fixed filename**, not a version-numbered glob.

## DB file

`~/.local/share/opencode/opencode.db` (WAL mode: `opencode.db-wal` /
`opencode.db-shm` sidecars appear alongside it once opencode has written
anything). `opencode db path` confirms the same path. Direct
`sqlite3.connect(f"file:{path}?mode=ro", uri=True)` reads succeed
concurrently with opencode holding the file open, same as Codex's own
read-only connection pattern.

Before any session/login, the data dir only had `log/` and `repos/` — the DB
and `auth.json` appear after the first login/session.

## Tables (`SELECT name FROM sqlite_master WHERE type='table'`)

```
workspace, data_migration, account_state, account, control_account,
credential, event_sequence, event, permission, project_directory, project,
message, part, session_context_epoch, session_input, session_message,
session, todo, session_share, migration
```

Only `session`, `message`, and `part` matter for this adapter.
`project`/`project_directory`/`workspace` exist for multi-root/remote-server
scenarios but were empty or a single placeholder row in this single-machine
capture, and are **not** needed — `session.directory`/`session.title` are
already direct columns, no join required for cwd/title.

## `session` (columns the adapter reads; the full table has ~29 columns
total — the rest are cost/token/model/permission bookkeeping the adapter
never touches)

```
id             TEXT PK   e.g. "ses_050be59b1ffesAv80i5I7m1tRv"
directory      TEXT NOT NULL   absolute cwd, e.g. "/tmp/opencode-capture"
title          TEXT NOT NULL   LLM-generated summary, NOT the literal prompt
time_updated   INTEGER (epoch ms)
time_archived  INTEGER, nullable — non-NULL means archived/hidden
```

Sample real row (trimmed to the fields above):
```json
{"id": "ses_050be59b1ffesAv80i5I7m1tRv", "directory": "/tmp/opencode-capture",
 "title": "Exact OK reply request", "time_updated": 1785351745359,
 "time_archived": null}
```

`detect_current()` orders by `time_updated DESC` with `time_archived IS NULL`
(mirrors `CodexHarness`'s archived-filter + recency-ordering; opencode has no
separate `recency_at_ms` column, `time_updated` is the only recency signal).

## Session id format

Prefix `ses_` + 26-char alphanumeric suffix, e.g.
`ses_050be59b1ffesAv80i5I7m1tRv`. Same `<3-char-prefix>_<26-char-suffix>`
shape is used for every entity: `msg_...` (message), `prt_...` (part).
Confirmed against `opencode session list` output, which prints the same
`ses_...` ids.

## Last prompt: requires a join, unlike Codex's flat columns

`session` has neither the prompt text nor a pointer to it. `message` only
carries a JSON `data` blob with a `role` (`"user"`/`"assistant"`) — the text
itself lives on `part`, one-to-many under `message`:

```
message: id, session_id, time_created, time_updated, data (JSON: {"role": ...})
part:    id, message_id, session_id, time_created, time_updated,
         data (JSON: {"type": "text", "text": "..."} for readable content;
               other types seen: "step-start", "step-finish" — no "text" field)
```

Join path used by `OpencodeHarness._last_user_prompt`:

```sql
SELECT m.data AS msg_data, p.data AS part_data
FROM message m JOIN part p ON p.message_id = m.id
WHERE m.session_id = ?
ORDER BY m.time_created DESC, p.time_created DESC
```

...then, in Python (not SQL — deliberately not relying on SQLite's json1
extension, since `sqlite3.Row` access + `json.loads` is already how every
other adapter in apark.py parses its store's JSON, and it degrades the same
silent way if a row's JSON is ever malformed): walk the rows, skip anything
where `role != "user"` or `type != "text"`, return the first (i.e.
newest-by-`time_created`) matching `text`. If the join yields nothing at all
(no message/part rows for that session, e.g. a session with only a title and
no turns yet), `last_prompt` is simply omitted from the metadata dict rather
than raising.

Surprising: text captured via `opencode run "Reply with exactly: OK"`
contained literal embedded double-quote characters —
`{"type":"text","text":"\"Reply with exactly: OK\""}` — even though the
assistant's reply correctly matched the *unquoted* instruction. Apparent
opencode CLI quirk in how it stores the positional-array `run [message..]`
argument for display; not something this adapter needs to work around, just
noted so the literal value isn't mistaken for a bug in the fixture.

`session_input` and `session_message` were empty in this capture — they
exist for queued/async delivery and server/event-log bookkeeping, not used by
plain `opencode run` / TUI sessions.

## Resume argv

`opencode --help`'s default (TUI) command has its own top-level
`-s, --session <id>` flag (not only under `run`), so per the brief's decision
rule ("prefer the TUI form if it exists") that wins:

```
  -s, --session       session id to continue     [string]
  -c, --continue      continue the last session  [boolean]
```

Verified live: `opencode -s ses_050be59b1ffesAv80i5I7m1tRv`, run from a
*different* cwd than the session's own, opened the TUI already attached to
that exact session (title bar + transcript matched), and the footer
literally printed opencode's own self-documented hint:

```
  Session   Exact OK reply request
  Continue  opencode -s ses_050be59b1ffesAv80i5I7m1tRv
```

This also confirms the adapter's `resume_argv` needs no `--dir`/cwd
handling — opencode restores the session's own stored `directory` itself.

**Chosen `resume_argv`:** `["opencode", "-s", row["session_id"]]`.

## Fixture

The DB itself is **not** committed — `tests/test_harness.py`'s
`opencode_store` fixture builds a synthetic SQLite DB in `tmp_path` from the
`session`/`message`/`part` DDL captured above (same pattern as
`CODEX_DDL`/`codex_store`), so this README is the durable record of the real
schema and the fixture stays a plain Python-built stand-in.
