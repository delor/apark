# apark — multi-harness session parking (design)

Date: 2026-07-29
Status: approved (brainstorming session with Bartłomiej)
Supersedes the Claude-Code-only scope of
`2026-07-16-ccpark-session-tracker-design.md`; that spec remains the
reference for the core data model and CLI verbs.

## Goal

Extend ccpark from a Claude-Code-only tool into **apark** ("agent park"),
parking and resuming sessions across four agent harnesses with full parity:

- **claude** — Claude Code (existing behavior, refactored into an adapter)
- **opencode** — OpenCode
- **codex** — GPT Codex CLI
- **pi** — Pi

Full parity means: per-harness transcript discovery and metadata extraction
(title, cwd, git branch where available), auto-detect of the newest session,
native park/waiting command files in each harness's own command format, and a
correct resume command per harness.

The tool is renamed **ccpark → apark** (clean rename, no compatibility
alias).

## Non-goals

- Renaming the repo directory (`~/git/ccpark` stays until the user decides).
- Cross-machine sync, TUI, or any feature beyond the existing verb set.
- Harnesses beyond the four listed (the adapter registry makes additions
  cheap, but none are speculatively included).
- PR-link extraction for non-Claude harnesses (stays Claude-only).

## Architecture

`apark.py` remains a single self-contained, stdlib-only script.

A `Harness` adapter (plain class or namedtuple — no dependencies) defines:

| Member | Purpose |
|---|---|
| `name` | Registry key and DB value (`claude`, `opencode`, `codex`, `pi`) |
| `short` | 2-char list-column form (`cc`, `oc`, `cx`, `pi`) |
| `find_session(session_id) -> bool` | Whether this harness's store contains the session id — used by `add`'s cross-harness inference (unique/ambiguous/none). Replaces the path-centric `find_transcript(session_id)` from the original design: a SQLite-backed store (codex, opencode) has no single "transcript path" to hand back, only a yes/no existence check. |
| `detect_current()` | Newest session id in this harness's store, or None |
| `extract_metadata(session_id)` | Dict of `cwd`, `project`, `title`, `last_prompt`, `git_branch` (whatever the format provides; missing keys omitted). Takes the session id, not a path — each adapter resolves the id to its own store location (glob for JSONL harnesses, `SELECT ... WHERE id=?` for SQLite ones) internally. |
| `resume_argv(row)` | argv list for resuming, e.g. `["claude", "-r", id]` |
| `current_mtime()` *(optional)* | Newest mtime (epoch seconds) in this harness's store, or None if unknown/empty. Added beyond the original four members to support `detect_current_any()`, which ranks the most-recently-active session across every registered harness; a harness that doesn't implement it inherits the base class default (`None`, treated as least-recent). |

A module-level `HARNESSES` ordered dict registers the four adapters. The
existing Claude functions (`find_transcript`, `extract_metadata`,
`detect_current_session`) move into the `claude` adapter essentially
unchanged. The DB layer, list/find/edit/done/rm, ordering, and formatting
stay harness-agnostic apart from reading the new column.

Store lookups tolerate missing directories: a harness that isn't installed
contributes nothing to search or auto-detect, silently.

## Data model

Schema version 1 → 2. One new column:

```sql
ALTER TABLE sessions ADD COLUMN harness TEXT NOT NULL DEFAULT 'claude';
```

Migration runs when `PRAGMA user_version` < 2, inside a single transaction
with the version bump; failure aborts cleanly (no half-migrated DB). Existing
rows are correct under the default. `session_id` remains globally UNIQUE
(harness ids are UUID-like; `--harness` on `add` disambiguates the
theoretical collision).

## CLI behavior

- **`apark add <id>`** — searches every registered harness's store for the
  id. Exactly one match → that harness is stored. Zero or multiple matches →
  error listing what was searched; `--harness <name>` forces.
- **`apark add`** (no id) — auto-detects the newest session **across all
  harnesses** (newest mtime wins). Remains a documented last resort; the
  command files keep instructing agents to pass their own id explicitly.
- **`apark resume <ref>`** — dispatches to the row's adapter: chdir to `cwd`,
  `execvp(adapter.resume_argv(row))`. `--print` prints the equivalent shell
  command. Missing binary or cwd → print command with "run manually", exit 1.
- **`apark list/find/show`** — rows show the harness short-code column;
  `list` and `find` gain `--harness <name>` filtering.
- Env override renamed `CCPARK_DB` → `APARK_DB`.

## Per-harness adapters

**Verified 2026-07-29** against each harness's actual installed copy (codex
0.146.0, opencode 1.18.9, pi 0.82.1) and cross-checked against the
implementation in `apark.py`, the capture notes in
`tests/fixtures/pi/README.md` / `tests/fixtures/opencode/README.md`, and the
install-target comments in each `commands/<harness>/park.md`. This table
replaces the pre-implementation expectations that used to live here — store
shapes turned out to differ from the original guess in every non-claude row
(opencode is SQLite, not per-project JSON; codex's rollout path was wrong;
pi's session-id-in-filename scheme needed the mangled-cwd rule spelled out).

| Harness | Store | Resume | Command file location |
|---|---|---|---|
| claude | JSONL, one file per session: `~/.claude/projects/<mangled-cwd>/<session-id>.jsonl` | `claude -r <id>` | `~/.claude/commands/*.md` |
| codex | SQLite: `~/.codex/state_N.sqlite`, highest `N` wins; `threads` table (`id`, `cwd`, `name`/`title`, `first_user_message`/`preview`, `git_branch`, recency columns) | `codex resume <id>` | `~/.codex/prompts/*.md` (i.e. `$CODEX_HOME/prompts/`) |
| opencode | SQLite, fixed filename: `~/.local/share/opencode/opencode.db` (WAL; `-wal` sidecar's mtime also considered for freshness); `session` table (`id`, `directory`, `title`, `time_updated`, `time_archived`) direct-column for cwd/title, joined with `message`→`part` (matched on `message_id`, filtered to `role="user"` / `type="text"`) for `last_prompt` since no flat prompt column exists | `opencode -s <id>` | `~/.config/opencode/command/*.md` (singular; the binary and current docs both also accept the plural `commands/`) |
| pi | JSONL: `~/.pi/agent/sessions/<mangled-cwd>/<timestamp>_<session-id>.jsonl` — mangled-cwd is `"--" + cwd.strip("/").replace("/", "-") + "--"` (double-dash-wrapped, distinct from claude's single-leading-dash scheme); session id is the substring after the filename's first `_`, not the whole basename | `pi --session <id>` | `~/.pi/agent/prompts/*.md` |

opencode and pi don't persist git branch at all. codex's `threads` table does
have a `git_branch` column, which `CodexHarness.extract_metadata` reads when
present (covered by `tests/test_harness.py`) — but the user's local
`state_N.sqlite` has 0 rows to check, so whether codex actually populates
that column in practice is unverified. PR info is persisted by none of the
three (stays claude-only, per Non-goals). apark's live
`current_git_branch(cwd)` fallback covers branch for every harness
regardless, including codex if its own column ever comes back empty.
Metadata gaps are otherwise fine: adapters return what the format provides;
DB columns are nullable and `add`'s merge logic already copes.

## Command files

Repo layout:

```
commands/
  claude/park.md      (moved from commands/park.md, git mv)
  claude/waiting.md
  opencode/…          (native format per harness, same workflow)
  codex/…
  pi/…
```

All four teach the identical workflow: resolve own session id → draft a 3–6
bullet recap → show for approval → `apark add <id> --recap -`. How a session
resolves its own id is harness-specific (Claude: scratchpad-path directory
name; others: env var or documented fallback — part of the verify step).

## install.sh

- Always: `chmod +x apark.py`, symlink `~/.bin/apark` → `apark.py`. The old
  `~/.bin/ccpark` symlink, if present and pointing into this repo, is
  removed.
- **Default:** detect installed harnesses (config dir exists or binary on
  PATH) and install command files for **all detected** ones.
- **`--harness <name>` (repeatable):** install only the named harnesses.
  Explicit selection overrides detection — a named-but-undetected harness is
  installed anyway with a NOTE. Unknown name → error listing valid names.
- Never-clobber rule unchanged: only absent paths or existing symlinks are
  (re)linked; a real file prints `SKIP … resolve manually` and exit code 1.
- NOTEs preserved: `~/.bin` off PATH; global instructions (CLAUDE.md /
  AGENTS.md equivalents) missing their apark section.

## Rename & migration

- `git mv ccpark.py apark.py`; prog name, docstrings, and docs updated.
- DB: default path `~/.apark/apark.db`. On startup, if the new DB is absent
  and `~/.ccpark/ccpark.db` exists, **move** it to the new path and print a
  one-line notice. `~/.ccpark/` is left for the user to delete.
- Tests' env override becomes `APARK_DB`.
- Follow-ups outside this repo (dotfiles): update the global CLAUDE.md
  ccpark section to apark, and the slash-command wording. Tracked as a
  plan task, committed in dotfiles.

## Error handling

- Missing harness store directories → silently contribute nothing.
- Unparseable transcript lines → skipped (existing behavior).
- `add` id not found anywhere → error naming searched stores + `--harness`
  hint.
- `resume` with missing binary/cwd → print manual command, exit 1.
- Migration failure → abort transactionally with a clear message.

## Testing

- Existing pytest suite continues (env override renamed).
- Per adapter: `tests/fixtures/<harness>/` synthetic store (real structure
  captured during verify, fabricated content); tests for `find_transcript`,
  `extract_metadata`, `detect_current`, `resume_argv`.
- Cross-harness: `add` inference (unique / ambiguous / none), `--harness`
  forcing, list short-codes and `--harness` filter.
- Migration: v1 ccpark DB gains the column; rows read `harness='claude'`;
  old-path DB is moved to the new path.
- install.sh smoke test with `HOME` in a temp dir: detection, `--harness`
  selection, never-clobber rule.
