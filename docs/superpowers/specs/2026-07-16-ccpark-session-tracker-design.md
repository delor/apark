# ccpark — Claude Code session parking tracker

**Date:** 2026-07-16
**Status:** Design (approved for planning)

## Problem

I run many Claude Code (CC) sessions concurrently. A lot of them get parked
mid-work waiting on an *external* action — a PR review, an infra deploy, a
colleague, a scheduled event — and I want to return to them days later. Today I
lose track of which sessions are waiting, what they were about, and how to jump
back in. I need a durable place to record "come back to this one" plus enough
context to resume cold, and a fast way to find those sessions again.

## Goals

- Save ("park") a reference to a CC session with enough metadata to resume it
  cold after days away.
- Auto-capture everything derivable from the session itself; only ask me for the
  *why* (a note) and, optionally, a recap and a check-back date.
- Two equal surfaces over one source of truth: a standalone CLI I run in any
  terminal, and conversational access from inside a CC session.
- Make "what am I waiting on?" and "resume that one" one command each.

## Non-goals

- Not a general session browser or transcript viewer (CC's own `/resume`
  already lists everything). ccpark is a *curated* shortlist of parked work.
- No daemon, no background sync, no auto-parking of every session. Parking is an
  explicit act.
- No server, no network, no external dependencies.

## Decisions (from brainstorming)

1. **Both interfaces**, with the CLI as the single source of truth. The
   conversational path is CC calling the same CLI over Bash — no second code
   path.
2. **Flexible waiting model:** freeform `note` always available; `status`
   defaults to `waiting`; `check_back` date is optional. Structure when wanted,
   zero friction when not.
3. **Recap: CC auto-drafts, user tweaks, then stored.** A plain script has no
   LLM, so recap *generation* is a CC-side responsibility; the CLI only stores
   and displays it (and accepts one via stdin/arg/`$EDITOR`).
4. **Slash commands** `/park` and `/waiting` in addition to the CLI + a
   CLAUDE.md integration block.
5. **Naming/paths:** command `ccpark`; DB at `~/.ccpark/ccpark.db`.

## Architecture

Single-file Python 3 script (`ccpark.py`, stdlib only: `sqlite3`, `argparse`,
`json`, `glob`, `datetime`, `os`). Zero third-party dependencies so a Python
upgrade can't break it.

```
~/git/ccpark/                     source of truth (git repo)
  ccpark.py                       the CLI (executable, #!/usr/bin/env python3)
  tests/                          pytest suite (uses CCPARK_DB temp override)
  docs/superpowers/specs/         this spec
~/.bin/ccpark                     symlink -> ~/git/ccpark/ccpark.py (already on PATH)
~/.ccpark/ccpark.db               SQLite database (auto-created on first run)
~/.claude/commands/park.md        /park slash command
~/.claude/commands/waiting.md     /waiting slash command
```

Keeping the script in `~/git/ccpark` and symlinking into `~/.bin` mirrors the
existing dotfiles pattern (`~/.claude/CLAUDE.md` and `settings.json` are already
symlinks into `~/git`), so the tool is version-controlled and gets the preferred
linear-history workflow.

**DB path resolution:** default `~/.ccpark/ccpark.db`; overridable via the
`CCPARK_DB` environment variable (used by tests and available for ad-hoc use).
The directory and DB are created lazily on first run.

## Data model

One table, `sessions`. `PRAGMA user_version` carries a schema version for future
migrations (starts at `1`).

```sql
CREATE TABLE IF NOT EXISTS sessions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,  -- short handle, e.g. #12
    session_id   TEXT    NOT NULL UNIQUE,            -- CC session UUID
    cwd          TEXT    NOT NULL,                   -- project dir (for resume)
    project      TEXT,                               -- basename(cwd), for filtering
    title        TEXT,                               -- custom-title || ai-title
    last_prompt  TEXT,                               -- last prompt snapshot
    git_branch   TEXT,
    pr_number    INTEGER,
    pr_url       TEXT,
    note         TEXT,                               -- why parked / what waiting on
    recap        TEXT,                               -- CC-drafted, user-edited
    status       TEXT    NOT NULL DEFAULT 'waiting'
                         CHECK (status IN ('waiting','active','done')),
    check_back   TEXT,                               -- ISO date YYYY-MM-DD, nullable
    tags         TEXT,                               -- comma-separated, nullable
    created_at   TEXT    NOT NULL,                   -- ISO 8601
    updated_at   TEXT    NOT NULL                    -- ISO 8601
);
CREATE INDEX IF NOT EXISTS idx_sessions_status     ON sessions(status);
CREATE INDEX IF NOT EXISTS idx_sessions_check_back ON sessions(check_back);
CREATE INDEX IF NOT EXISTS idx_sessions_project    ON sessions(project);
```

**Field ownership.** Auto-extracted (never typed): `session_id`, `cwd`,
`project`, `title`, `last_prompt`, `git_branch`, `pr_number`, `pr_url`.
User-provided (all optional): `note`, `recap`, `status`, `check_back`, `tags`.

**Upsert on `session_id`.** Re-parking a session already in the DB updates the
mutable fields (note, recap, status, check_back, tags, refreshed auto-metadata,
`updated_at`) and keeps the same `id`. Fields not supplied on re-park are left
as-is (not clobbered to NULL). **Exception:** re-parking a session whose status
is `done`, without an explicit `--status`, reopens it to `waiting` — re-parking a
resolved session means it's back in the waiting queue.

## Metadata extraction

Given a `session_id`, locate its transcript by globbing
`~/.claude/projects/*/<session_id>.jsonl` (the UUID is globally unique across
project dirs). Parse line-by-line, tolerating malformed lines (skip on JSON
error), tracking the **last** seen value of each:

- `cwd` → `cwd`; `project` = `os.path.basename(cwd)`
- `gitBranch` → `git_branch`
- `type=="ai-title"` → `aiTitle`; `type=="custom-title"` → `customTitle`.
  `title` = `customTitle` if present else `aiTitle`.
- `type=="last-prompt"` → `lastPrompt`
- `type=="pr-link"` → `prNumber`, `prUrl`

If no transcript is found, `add` still works when `--cwd` is supplied (or an
existing row is being updated); it warns that auto-metadata was unavailable.

## Current-session detection

When `add` (or `/park`) is invoked without an explicit session id:

- **Inside a CC session**, CC knows its own id (it appears in the CC scratchpad
  path and is the most-recently-written `.jsonl` in the project dir) and passes
  it explicitly to `ccpark add <id>`.
- **From a bare terminal**, `ccpark add` with no id picks the
  most-recently-modified `.jsonl` under `~/.claude/projects/` and prints which
  session it chose (`Using most recent session: "<title>" (<id>) in <cwd>`).
  This auto-detect is a last resort: with several sessions running, the newest
  transcript on disk may belong to a different session, so the primary path
  (and what `/park` does) is always to pass the explicit id from CC's scratchpad
  path.

## CLI commands

Exit non-zero with a clear message on user error (unknown id, missing required
field). All timestamps ISO 8601; all dates `YYYY-MM-DD`.

### `ccpark add [SESSION_ID] [options]`
Park (or re-park) a session.
- `SESSION_ID` optional; omitted → current-session detection above.
- `--cwd PATH` override/supply cwd (needed only if transcript absent).
- `--note TEXT` freeform note.
- `--status {waiting,active,done}` default `waiting`.
- `--check-back DATE` optional `YYYY-MM-DD`.
- `--recap TEXT` | `--recap -` (read stdin) | (none → leave unchanged). The
  `/park` flow pipes the CC-drafted recap in via `--recap -`.
- `--tag TAG` (repeatable) → stored comma-joined.
- Behavior: extract metadata, upsert on `session_id`, print the assigned `#id`
  and a one-line confirmation.

### `ccpark list [options]`
Default view: `status='waiting'` only.
- `--all` every status; `--status S` filter; `--repo NAME` filter by project
  (case-insensitive substring); `--due` only overdue/due-today.
- **Ordering:** overdue first, then due-today, then future check-back ascending,
  then rows without a check-back by `updated_at` descending.
- **Row:** `FLAG  #id  project  note(truncated)  status  <check_back|age>` where
  FLAG is `OVERDUE` / `DUE` / blank. Age shown as `Nd ago` when no check_back.

### `ccpark find QUERY`
Case-insensitive substring search across `title`, `note`, `recap`,
`last_prompt`, `project`, `tags`. Prints matches in `list` row format.

### `ccpark show ID`
Full record for a `#id` or `session_id`, including recap in full and a
ready-to-paste resume command.

### `ccpark resume ID`
Look up the row, `chdir(cwd)`, then `execvp("claude", ["claude", "-r",
session_id])` — replaces the process, dropping straight into the interactive
resumed session. `--print` instead prints `cd <cwd> && claude -r <session_id>`.
If `cwd` no longer exists or `claude` isn't found, error out and fall back to
printing the command.

### `ccpark done ID` / `ccpark rm ID` / `ccpark edit ID [options]`
- `done`: set `status='done'`, bump `updated_at`.
- `rm`: delete the row directly — no confirmation prompt, so Claude Code can call
  it non-interactively.
- `edit`: update any of `--note/--status/--check-back/--tag/--recap`.

## Claude Code integration

### CLAUDE.md block
Add a section to the global CLAUDE.md (`~/git/dotfiles/.claude/CLAUDE.md`, the
symlink target) teaching CC the workflow: how to resolve its own session id;
that "park/save this session" → draft a 3–6 bullet recap (done / blocked-on /
next steps) from the transcript, show it, and on approval run
`ccpark add <id> --note "…" --recap -` (recap piped on stdin); and that "what am
I waiting on / list parked sessions" → run `ccpark list`. Exact wording drafted
during implementation.

### Slash commands
- `~/.claude/commands/park.md` — `/park [note]`: resolve current session id,
  draft recap, show draft, park on approval with `$ARGUMENTS` as the note.
- `~/.claude/commands/waiting.md` — `/waiting`: run `ccpark list` and present it.

## Edge cases

- First run auto-creates `~/.ccpark/` and the DB (applies schema).
- Transcript not found → `add` proceeds if `cwd` is known, warns about missing
  auto-metadata; otherwise errors asking for `--cwd`.
- Re-park (duplicate `session_id`) → upsert, `#id` preserved, unsupplied fields
  untouched.
- `resume` with a deleted cwd or absent `claude` binary → error + print the
  command instead of failing silently.
- Malformed transcript lines are skipped, not fatal.

## Testing

Pytest suite driven against a temp DB via `CCPARK_DB`, following TDD:

- Schema/DB creation and `user_version`.
- `add` inserts; re-`add` upserts and preserves `#id`; unsupplied fields
  untouched on re-park.
- Metadata extraction from a fixture `.jsonl` (title precedence
  custom > ai, last-value-wins for cwd/branch, pr-link capture).
- `list` default filters to waiting; ordering (overdue → due → future → undated);
  `--due`, `--repo`, `--status`, `--all`.
- `find` matches across the intended columns, case-insensitive.
- `check_back` flag computation (OVERDUE/DUE/blank) against a fixed "today".
- `done`/`rm`/`edit` state transitions.
- `resume --print` emits the correct command; `resume` refuses gracefully when
  cwd is missing.

## Installation

1. `chmod +x ~/git/ccpark/ccpark.py`; symlink `~/.bin/ccpark` → it.
2. Drop `park.md` / `waiting.md` into `~/.claude/commands/`.
3. Append the ccpark section to the global CLAUDE.md.
4. First `ccpark` invocation creates `~/.ccpark/ccpark.db`.
