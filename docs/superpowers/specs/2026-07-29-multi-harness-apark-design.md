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
| `find_transcript(session_id)` | Absolute path of the session's transcript/store entry, or None |
| `detect_current()` | Newest session id in this harness's store, or None |
| `extract_metadata(path)` | Dict of `cwd`, `project`, `title`, `last_prompt`, `git_branch` (whatever the format provides; missing keys omitted) |
| `resume_argv(row)` | argv list for resuming, e.g. `["claude", "-r", id]` |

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

The adapter *interface* above is fixed. Store paths, transcript formats, and
resume flags for the three new harnesses are recorded here as expectations;
**each adapter's implementation starts with a verify-locally step** against
the user's installed copy (all three are installed), and the plan treats the
verified reality as authoritative over this table.

| Harness | Expected store | Expected resume | Command file location |
|---|---|---|---|
| opencode | `~/.local/share/opencode/` (per-project session JSON) | `opencode --session <id>` (or current equivalent) | `~/.config/opencode/command/*.md` (frontmatter markdown) |
| codex | `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` | `codex resume <id>` | `~/.codex/prompts/*.md` |
| pi | to verify | to verify | to verify |

Metadata gaps are fine: adapters return what the format provides; DB columns
are nullable and `add`'s merge logic already copes. The live-git-branch
override (`current_git_branch(cwd)`) applies to every harness since it reads
the repo, not the transcript.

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
