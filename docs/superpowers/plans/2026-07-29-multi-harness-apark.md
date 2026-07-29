# Multi-Harness apark Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rename ccpark to apark and extend it to park/resume sessions across four harnesses (claude, opencode, codex, pi) with full parity, per the approved spec `docs/superpowers/specs/2026-07-29-multi-harness-apark-design.md`.

**Architecture:** Single stdlib-only `apark.py` gains a `Harness` adapter registry; each adapter answers: where sessions live, how to detect the newest one, how to extract metadata, and how to resume. DB gains a `harness` column (schema v2). Per-harness command files live under `commands/<harness>/`; `install.sh` installs them for detected (or explicitly selected) harnesses.

**Tech Stack:** Python 3 stdlib only (sqlite3, glob, json, argparse, subprocess). pytest for tests. Bash for install.sh.

## Global Constraints

- `apark.py` stays a **single file**, stdlib only — no pip dependencies, ever.
- Commit messages: sentence-case summary line, **no AI-attribution trailers** (no Co-Authored-By/Signed-off-by), linear history (no merge commits).
- install.sh never overwrites a real file — only absent paths or existing symlinks get (re)linked.
- Missing harness stores must degrade silently (harness not installed → contributes nothing, no error output).
- All timestamps/dates in the DB stay ISO-8601 strings, as today.
- Tests must never touch the real `~/.apark`, `~/.claude`, `~/.codex`, `~/.pi`, or `~/.local/share/opencode` — always temp dirs via `monkeypatch`.

## Verified harness facts (2026-07-29, this machine)

These were verified live and are authoritative over the spec's expectations table:

| Harness | Store | Resume | Command files |
|---|---|---|---|
| claude | `~/.claude/projects/<mangled-cwd>/<session-id>.jsonl` | `claude -r <id>` | `~/.claude/commands/*.md` |
| codex (0.5x, mid-2026) | SQLite `~/.codex/state_5.sqlite`, table `threads` (cols incl. `id`, `cwd`, `title`, `name`, `git_branch`, `first_user_message`, `preview`, `updated_at_ms`, `recency_at_ms`, `archived`). **Filename version drifts** — glob `state_*.sqlite`, pick highest N. | `codex resume <id>` (UUID or session name) | `~/.codex/prompts/*.md` (dir may not exist yet — to confirm in Task 9) |
| opencode (1.18.9) | SQLite under `~/.local/share/opencode/` (file appears after first session; exact filename captured in Task 8). `opencode db "<sql>"` can introspect it. | `opencode run -s <id>` continues non-interactively; TUI resume flag confirmed in Task 8 | `~/.config/opencode/command/*.md` |
| pi (0.82.1) | `~/.pi/agent/sessions/<mangled-cwd>/` (file format captured in Task 7) | `pi --session <id>` (accepts partial UUID) | prompt templates; discovery dir confirmed in Task 7 |

---

### Task 1: Rename ccpark.py → apark.py

**Files:**
- Rename: `ccpark.py` → `apark.py` (git mv)
- Modify: `apark.py` (prog name, docstring, env var), `conftest.py` (comment only), all of `tests/test_cli.py`, `tests/test_db.py`, `tests/test_extract.py`, `tests/test_mutations.py`, `tests/test_queries.py`

**Interfaces:**
- Consumes: existing module API (`connect`, `add_session`, `main`, …) — unchanged signatures.
- Produces: module importable as `apark`; env override `APARK_DB`; default DB path `~/.apark/apark.db`; `argparse prog="apark"`.

- [ ] **Step 1: git mv and mechanical rename**

```bash
cd ~/git/ccpark
git mv ccpark.py apark.py
grep -rl ccpark tests/ conftest.py | xargs sed -i 's/import ccpark/import apark/g; s/ccpark\./apark./g; s/CCPARK_DB/APARK_DB/g'
```

- [ ] **Step 2: Update constants in apark.py**

In `apark.py` change:
- docstring → `"""apark — park agent sessions (claude/opencode/codex/pi) and resume them later."""`
- `DB_ENV = "APARK_DB"`, `DEFAULT_DB = "~/.apark/apark.db"`
- `argparse.ArgumentParser(prog="apark", description="Park agent sessions and resume them later.")`

- [ ] **Step 3: Run full suite**

Run: `cd ~/git/ccpark && python3 -m pytest -q`
Expected: all existing tests PASS (they set `APARK_DB` via the renamed fixture).

- [ ] **Step 4: Commit**

```bash
git add -A && git commit -m "Rename ccpark to apark (module, env var, default DB path)"
```

### Task 2: Legacy DB auto-move

**Files:**
- Modify: `apark.py` (`connect()` area)
- Test: `tests/test_db.py`

**Interfaces:**
- Produces: `_migrate_legacy_db(new_path)` — if `new_path` missing and `~/.ccpark/ccpark.db` exists, move it and print one notice line to stderr. Called from `connect()` only when using the default path (not when `APARK_DB` is set — tests and explicit overrides must not trigger it).

- [ ] **Step 1: Write failing test**

```python
def test_legacy_db_moved(tmp_path, monkeypatch, capsys):
    old = tmp_path / ".ccpark" / "ccpark.db"
    old.parent.mkdir()
    conn = sqlite3.connect(old); conn.execute("CREATE TABLE t(x)"); conn.close()
    new = tmp_path / ".apark" / "apark.db"
    apark._migrate_legacy_db(str(new), legacy=str(old))
    assert new.exists() and not old.exists()
    assert "moved" in capsys.readouterr().err.lower()

def test_legacy_db_not_moved_when_new_exists(tmp_path):
    old = tmp_path / "old.db"; old.write_bytes(b"")
    new = tmp_path / "new.db"; new.write_bytes(b"x")
    apark._migrate_legacy_db(str(new), legacy=str(old))
    assert old.exists()
```

- [ ] **Step 2: Run to verify failure** — `python3 -m pytest tests/test_db.py -q` → FAIL (`_migrate_legacy_db` not defined).

- [ ] **Step 3: Implement**

```python
LEGACY_DB = "~/.ccpark/ccpark.db"

def _migrate_legacy_db(new_path, legacy=None):
    legacy = os.path.expanduser(legacy or LEGACY_DB)
    if os.path.exists(new_path) or not os.path.exists(legacy):
        return
    os.makedirs(os.path.dirname(os.path.abspath(new_path)), exist_ok=True)
    os.replace(legacy, new_path)
    print(f"apark: moved legacy DB {legacy} -> {new_path}", file=sys.stderr)
```

In `connect()`: call `_migrate_legacy_db(path)` first **only if** `os.environ.get(DB_ENV)` is unset.

- [ ] **Step 4: Suite passes** — `python3 -m pytest -q` → PASS.
- [ ] **Step 5: Commit** — `git add -A && git commit -m "Move legacy ccpark DB to ~/.apark on first run"`

### Task 3: Schema v2 — harness column

**Files:**
- Modify: `apark.py` (SCHEMA_VERSION, SCHEMA, `connect()`, `add_session` INSERT)
- Test: `tests/test_db.py`

**Interfaces:**
- Produces: `sessions.harness TEXT NOT NULL DEFAULT 'claude'`; `add_session(..., harness=None)` stores it (None → `'claude'`); rows expose `row["harness"]`.

- [ ] **Step 1: Failing tests**

```python
def test_v1_db_migrates_to_v2(tmp_path):
    path = str(tmp_path / "v1.db")
    conn = sqlite3.connect(path)
    conn.executescript(V1_SCHEMA)  # copy the pre-change SCHEMA constant into the test as V1_SCHEMA
    conn.execute("PRAGMA user_version = 1")
    conn.execute("INSERT INTO sessions (session_id, cwd, created_at, updated_at)"
                 " VALUES ('s1','/tmp','2026-07-29T10:00:00','2026-07-29T10:00:00')")
    conn.commit(); conn.close()
    conn = apark.connect(path)
    row = conn.execute("SELECT harness FROM sessions WHERE session_id='s1'").fetchone()
    assert row["harness"] == "claude"
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2

def test_add_session_stores_harness(db):
    conn = apark.connect(db)
    row = apark.add_session(conn, "sx", cwd="/tmp", auto=False, harness="codex")
    assert row["harness"] == "codex"
```

- [ ] **Step 2: Run to verify failure** — FAIL (no `harness` column / unexpected kwarg).

- [ ] **Step 3: Implement**

- `SCHEMA_VERSION = 2`; add `harness TEXT NOT NULL DEFAULT 'claude',` to `SCHEMA` after `session_id`.
- In `connect()`, replace the unconditional `PRAGMA user_version` write with:

```python
ver = conn.execute("PRAGMA user_version").fetchone()[0]
if ver < 2:
    have = [r[1] for r in conn.execute("PRAGMA table_info(sessions)")]
    conn.execute("BEGIN")
    try:
        if "harness" not in have:
            conn.execute("ALTER TABLE sessions ADD COLUMN harness TEXT NOT NULL DEFAULT 'claude'")
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.execute("COMMIT")
    except sqlite3.Error:
        conn.execute("ROLLBACK")
        raise
```

- `add_session(..., harness=None)`: insert `harness or "claude"`; on update, `set_if("harness", harness)`.

- [ ] **Step 4: Suite passes.**
- [ ] **Step 5: Commit** — `git commit -am "Add harness column (schema v2) with transactional migration"`

### Task 4: Harness registry + claude adapter

**Files:**
- Modify: `apark.py`
- Test: `tests/test_extract.py` (adjust call sites), new `tests/test_harness.py`

**Interfaces:**
- Produces:

```python
class Harness:
    # name: str; short: str (2 chars); store_root: str (patchable in tests)
    def find_session(self, session_id): ...   # -> bool
    def detect_current(self): ...             # -> session_id | None
    def extract_metadata(self, session_id): ... # -> dict (subset of: cwd, project, title, last_prompt, git_branch, pr_number, pr_url)
    def resume_argv(self, row): ...           # -> list[str]

HARNESSES: dict[str, Harness]  # ordered: claude, opencode, codex, pi (opencode/codex/pi added in later tasks)
```

`ClaudeHarness` wraps the existing `find_transcript` / `detect_current_session` / `extract_metadata` bodies (metadata takes session_id and resolves the path itself). Module-level `resume_command(row)` becomes `"cd <q(cwd)> && " + shlex.join(adapter.resume_argv(row))` where adapter = `HARNESSES[row["harness"]]`.

- [ ] **Step 1: Failing tests** (`tests/test_harness.py`)

```python
import apark

def test_claude_registered():
    h = apark.HARNESSES["claude"]
    assert h.short == "cc"

def test_claude_metadata_from_fixture(tmp_path, monkeypatch):
    proj = tmp_path / "-tmp-proj"; proj.mkdir()
    fixture = open("tests/fixtures/sample.jsonl").read()
    (proj / "abc-123.jsonl").write_text(fixture)
    monkeypatch.setattr(apark.HARNESSES["claude"], "store_root", str(tmp_path))
    md = apark.HARNESSES["claude"].extract_metadata("abc-123")
    assert md["cwd"]  # same values test_extract.py asserts today

def test_resume_command_dispatches(db):
    conn = apark.connect(db)
    row = apark.add_session(conn, "s-c", cwd="/tmp/x", auto=False, harness="claude")
    assert apark.resume_command(row) == "cd /tmp/x && claude -r s-c"
```

- [ ] **Step 2: Verify failure.**
- [ ] **Step 3: Implement** — introduce a `Harness` base class holding `name`/`short`/`store_root`; move the three claude functions onto `ClaudeHarness` (bodies unchanged, `PROJECTS_DIR` becomes its `store_root` default). Keep thin module-level wrappers (`find_transcript(...)` etc. delegating to `HARNESSES["claude"]`) so `add_session`/`cmd_add` code churn stays minimal in this task; `test_extract.py` keeps passing via the wrappers. `cmd_resume` builds `argv = adapter.resume_argv(row)` and `os.execvp(argv[0], argv)`.
- [ ] **Step 4: Full suite passes.**
- [ ] **Step 5: Commit** — `git commit -am "Introduce harness adapter registry; claude becomes first adapter"`

### Task 5: Harness-aware add/list/find/show/resume

**Files:**
- Modify: `apark.py` (`add_session`, `cmd_add`, `list_sessions`, `find_sessions`, `format_row`, parser)
- Test: `tests/test_cli.py`, `tests/test_queries.py`

**Interfaces:**
- Produces:
  - `infer_harness(session_id)` → name if exactly one adapter's `find_session` is True; raises `ValueError` listing searched stores on zero; raises listing matches on >1.
  - `apark add <id> [--harness NAME]`; bare `apark add [--harness NAME]` auto-detects newest session (within one harness when `--harness` given, else newest mtime across all).
  - `list`/`find` accept `--harness NAME`; `format_row` prefixes the project column with the adapter short code (`cc kushki-payment-gateway`).
  - `add_session` uses the inferred/forced harness's `extract_metadata`.

- [ ] **Step 1: Failing tests**

Use two fake adapters registered via fixture (monkeypatch a copy of `HARNESSES`) whose `find_session`/`detect_current`/`extract_metadata` are controlled in-test; cover: unique inference; zero-match error message contains both store names and `--harness` hint; forced `--harness` skips inference; bare add with `--harness` uses that adapter's `detect_current`; `list --harness` filters; `format_row` contains the short code.

```python
class FakeHarness(apark.Harness):
    def __init__(self, name, short, ids, newest=None):
        super().__init__(name=name, short=short, store_root="/nonexistent")
        self.ids, self.newest = set(ids), newest
    def find_session(self, sid): return sid in self.ids
    def detect_current(self): return self.newest
    def extract_metadata(self, sid): return {"cwd": f"/fake/{self.name}"}
    def resume_argv(self, row): return [self.name, row["session_id"]]

@pytest.fixture
def fakes(monkeypatch):
    reg = {"alpha": FakeHarness("alpha", "aa", {"s-a"}, newest="s-a"),
           "beta": FakeHarness("beta", "bb", {"s-b"})}
    monkeypatch.setattr(apark, "HARNESSES", reg)
    return reg

def test_infer_unique(fakes):
    assert apark.infer_harness("s-a") == "alpha"

def test_infer_none_lists_stores(fakes):
    with pytest.raises(ValueError) as e:
        apark.infer_harness("nope")
    assert "alpha" in str(e.value) and "--harness" in str(e.value)
```

- [ ] **Step 2: Verify failures.**
- [ ] **Step 3: Implement** (inference, flags, short-code in `format_row`, `--harness` on add/list/find; `detect_current_session()` wrapper becomes cross-harness: newest of each adapter's `detect_current` by store mtime, or the single adapter's when forced).
- [ ] **Step 4: Full suite passes.**
- [ ] **Step 5: Commit** — `git commit -am "Make add/list/find/resume harness-aware with inference and --harness"`

### Task 6: Codex adapter

**Files:**
- Modify: `apark.py`
- Test: `tests/test_harness.py`; fixture builder inline in test (synthetic SQLite, no binary files in repo)

**Interfaces:**
- Produces: `CodexHarness` registered as `codex` / short `cx`. `store_root` default `~/.codex`; DB file = highest-N `state_*.sqlite` under it. `resume_argv` → `["codex", "resume", id]`.

- [ ] **Step 1: Failing tests**

```python
CODEX_DDL = """CREATE TABLE threads (
  id TEXT, cwd TEXT, title TEXT, name TEXT, git_branch TEXT,
  first_user_message TEXT, preview TEXT, updated_at_ms INTEGER,
  recency_at_ms INTEGER, archived INTEGER DEFAULT 0)"""

@pytest.fixture
def codex_store(tmp_path, monkeypatch):
    conn = sqlite3.connect(tmp_path / "state_5.sqlite")
    conn.execute(CODEX_DDL)
    conn.execute("INSERT INTO threads VALUES ('u-1','/tmp/proj','Fix bug',NULL,'develop',"
                 "'please fix the bug','preview',1000,1000,0)")
    conn.execute("INSERT INTO threads VALUES ('u-2','/tmp/proj2',NULL,'named',NULL,"
                 "NULL,NULL,2000,2000,0)")
    conn.execute("INSERT INTO threads VALUES ('u-3','/tmp/x',NULL,NULL,NULL,NULL,NULL,3000,3000,1)")
    conn.commit(); conn.close()
    monkeypatch.setattr(apark.HARNESSES["codex"], "store_root", str(tmp_path))

def test_codex_find_and_metadata(codex_store):
    h = apark.HARNESSES["codex"]
    assert h.find_session("u-1") and not h.find_session("zz")
    md = h.extract_metadata("u-1")
    assert md == {"cwd": "/tmp/proj", "project": "proj", "title": "Fix bug",
                  "last_prompt": "please fix the bug", "git_branch": "develop"}
    assert h.extract_metadata("u-2")["title"] == "named"   # name wins over NULL title

def test_codex_detect_skips_archived(codex_store):
    assert apark.HARNESSES["codex"].detect_current() == "u-2"  # u-3 newest but archived

def test_codex_resume_argv(codex_store, db):
    conn = apark.connect(db)
    row = apark.add_session(conn, "u-1", cwd="/tmp/proj", auto=False, harness="codex")
    assert apark.HARNESSES["codex"].resume_argv(row) == ["codex", "resume", "u-1"]
```

- [ ] **Step 2: Verify failure** (KeyError: 'codex').
- [ ] **Step 3: Implement**

```python
class CodexHarness(Harness):
    def _db(self):
        cands = glob.glob(os.path.join(os.path.expanduser(self.store_root), "state_*.sqlite"))
        def n(p):
            try: return int(os.path.basename(p)[len("state_"):-len(".sqlite")])
            except ValueError: return -1
        return max(cands, key=n) if cands else None
    def _query(self, sql, params=()):
        path = self._db()
        if not path: return []
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            try: return conn.execute(sql, params).fetchall()
            finally: conn.close()
        except sqlite3.Error:
            return []
    def find_session(self, sid):
        return bool(self._query("SELECT 1 FROM threads WHERE id=?", (sid,)))
    def detect_current(self):
        rows = self._query("SELECT id FROM threads WHERE COALESCE(archived,0)=0 "
                           "ORDER BY COALESCE(recency_at_ms, updated_at_ms) DESC LIMIT 1")
        return rows[0]["id"] if rows else None
    def extract_metadata(self, sid):
        rows = self._query("SELECT * FROM threads WHERE id=?", (sid,))
        if not rows: return {}
        r = rows[0]; md = {}
        if r["cwd"]:
            md["cwd"] = r["cwd"]; md["project"] = os.path.basename(r["cwd"].rstrip("/"))
        title = r["name"] or r["title"]
        if title: md["title"] = title
        prompt = r["first_user_message"] or r["preview"]
        if prompt: md["last_prompt"] = prompt
        if r["git_branch"]: md["git_branch"] = r["git_branch"]
        return md
    def resume_argv(self, row):
        return ["codex", "resume", row["session_id"]]
```

Register `HARNESSES["codex"] = CodexHarness(name="codex", short="cx", store_root="~/.codex")`.

- [ ] **Step 4: Full suite passes.**
- [ ] **Step 5: Commit** — `git commit -am "Add codex adapter (SQLite threads table)"`

### Task 7: Pi adapter (capture-first)

**Files:**
- Create: `tests/fixtures/pi/` (captured session, sanitized), `tests/fixtures/pi/README.md` (findings)
- Modify: `apark.py`
- Test: `tests/test_harness.py`

**Interfaces:**
- Produces: `PiHarness` registered as `pi` / short `pi`; `store_root` default `~/.pi/agent/sessions`; `resume_argv` → `["pi", "--session", id]`.

- [ ] **Step 1: Capture a real session (requires configured provider key; if none, ask the user to run the command)**

```bash
mkdir -p /tmp/pi-capture && cd /tmp/pi-capture
pi -p "Reply with exactly: OK"
ls ~/.pi/agent/sessions/                      # find the -tmp-pi-capture-like dir
cat ~/.pi/agent/sessions/<dir>/<file>         # inspect format
```

Record in `tests/fixtures/pi/README.md`: the dir-name mangling rule, the session filename pattern (is the basename the session id? extension?), and which JSON fields carry cwd / title / last user prompt. Copy the file into `tests/fixtures/pi/` (redact prompt content if needed — structure matters, not content).

- [ ] **Step 2: Failing tests** — same shape as codex tests: `find_session` on the fixture id, `detect_current` (newest mtime across `<store_root>/*/*`), `extract_metadata` asserting the cwd/title/prompt values you captured (fill the literals from the fixture; the test must assert concrete values, not just key presence), `resume_argv == ["pi", "--session", "<id>"]`. Fixture setup copies `tests/fixtures/pi/` into `tmp_path` and monkeypatches `store_root`.

- [ ] **Step 3: Verify failure. Step 4: Implement** `PiHarness` mirroring `ClaudeHarness`'s glob/parse structure, adjusted to the captured filename pattern and JSON shape. If a metadata field doesn't exist in pi's format, the adapter simply doesn't return that key.

- [ ] **Step 5: Full suite passes. Step 6: Commit** — `git commit -am "Add pi adapter (captured session format)"`

### Task 8: OpenCode adapter (capture-first)

**Files:**
- Create: `tests/fixtures/opencode/README.md` (findings; fixture built synthetically in-test once schema is known)
- Modify: `apark.py`
- Test: `tests/test_harness.py`

**Interfaces:**
- Produces: `OpencodeHarness` registered as `opencode` / short `oc`; `resume_argv` per the verified flag.

- [ ] **Step 1: Capture**

```bash
cd /tmp && opencode run "Reply with exactly: OK"
find ~/.local/share/opencode -name "*.sqlite*" -o -name "*.db" | head
opencode session list                          # note the session id format
opencode --help | grep -iA1 "session\|continue"   # confirm TUI resume flag (expect -s/--session or 'opencode -c')
```

Record in the README: DB file path/name, table + column names for sessions (use `opencode db "SELECT name FROM sqlite_master WHERE type='table'"` then `opencode db "PRAGMA table_info(<table>)" --format json`), where cwd/title/prompt live, and the exact interactive resume argv. Decision rule for resume: prefer the TUI form (`["opencode", "-s", id]`-style) if it exists; else `["opencode", "run", "-s", id, "-c"]`.

- [ ] **Step 2: Failing tests** — synthetic SQLite fixture built in-test from the captured DDL (same pattern as Task 6's `codex_store`), covering find/detect/metadata/resume_argv with concrete asserted values.

- [ ] **Step 3–4: Implement + suite passes** — `OpencodeHarness` mirroring `CodexHarness`'s read-only SQLite structure with the captured file name, table, and columns.

- [ ] **Step 5: Commit** — `git commit -am "Add opencode adapter (SQLite store)"`

### Task 9: Per-harness command files

**Files:**
- Rename: `commands/park.md` → `commands/claude/park.md`, `commands/waiting.md` → `commands/claude/waiting.md` (git mv)
- Create: `commands/codex/park.md`, `commands/codex/waiting.md`, `commands/opencode/park.md`, `commands/opencode/waiting.md`, `commands/pi/park.md`, `commands/pi/waiting.md`

**Interfaces:**
- Consumes: `apark add <id> --harness <name> --recap -`, `apark add --harness <name>` (auto-detect within harness), `apark list`.
- Produces: command files in each harness's native format; install targets are wired in Task 10.

- [ ] **Step 1: Update claude files** — git mv into `commands/claude/`, replace every `ccpark` with `apark` in both files (workflow text otherwise unchanged; the scratchpad-path session-id rule stays).

- [ ] **Step 2: Write the three new park.md variants.** All teach the same flow; the session-id paragraph differs per harness:
  - **codex** (`~/.codex/prompts/park.md` target; confirm the prompts dir is honored by creating it and checking `/park` appears in `codex` — record result in the file's header comment): "You cannot reliably determine your own session id. Run `apark add --harness codex` (newest codex session) after confirming with the user that this is the only active codex session; otherwise ask the user for the id from `codex resume` picker."
  - **opencode** (frontmatter markdown per opencode custom-command docs): same auto-detect-with-confirmation pattern, `--harness opencode`.
  - **pi** (prompt template; discovery dir per `pi --help` / `pi config` — record verified dir in the file header): pi exposes the session file via `--session-dir`/session file path if discoverable; if not determinable from inside, same auto-detect pattern with `--harness pi`.
  - Each file's body: draft 3–6 bullet recap (done / blocked-on / next steps) → show user for approval → `printf '%s' "<recap>" | apark add <id-or-blank> --harness <name> --note "<why>" --recap -`.

- [ ] **Step 3: waiting.md variants** — one-liner files: run `apark list`, surface OVERDUE/DUE first (copy the claude waiting.md text, s/ccpark/apark/).

- [ ] **Step 4: Commit** — `git commit -am "Add per-harness park/waiting command files"`

### Task 10: Multi-harness install.sh

**Files:**
- Modify: `install.sh`
- Test: `tests/test_install.sh` (new, plain bash assertions), run manually

**Interfaces:**
- Consumes: `commands/<harness>/` layout from Task 9.
- Produces: `./install.sh [--harness NAME]...`

- [ ] **Step 1: Write the failing smoke test** (`tests/test_install.sh`)

```bash
#!/usr/bin/env bash
set -euo pipefail
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp"
mkdir -p "$tmp/.claude" "$tmp/.codex"          # "installed": claude, codex; not opencode/pi
repo="$(cd "$(dirname "$0")/.." && pwd)"
"$repo/install.sh" >"$tmp/out" 2>&1 || true
[ -L "$tmp/.bin/apark" ]
[ -L "$tmp/.claude/commands/park.md" ]
[ -L "$tmp/.codex/prompts/park.md" ]
[ ! -e "$tmp/.config/opencode/command/park.md" ]     # not detected -> not installed
"$repo/install.sh" --harness opencode >"$tmp/out2" 2>&1 || true
[ -L "$tmp/.config/opencode/command/park.md" ]        # explicit overrides detection
grep -q NOTE "$tmp/out2"                              # notes it wasn't detected
echo PASS
```

- [ ] **Step 2: Run it** — `bash tests/test_install.sh` → fails (no `--harness`, wrong layout).

- [ ] **Step 3: Rewrite install.sh** keeping the `link()` helper and never-clobber rule:
  - always: `chmod +x apark.py`; `mkdir -p ~/.bin`; link `~/.bin/apark`; if `~/.bin/ccpark` is a symlink into this repo, `rm` it.
  - harness table (name → detect-test → command-dir → files): claude → `[ -d ~/.claude ] || command -v claude` → `~/.claude/commands` → park.md waiting.md; codex → `[ -d ~/.codex ] || command -v codex` → `~/.codex/prompts` → …; opencode → `[ -d ~/.local/share/opencode ] || command -v opencode` → `~/.config/opencode/command` → …; pi → `[ -d ~/.pi ] || command -v pi` → the dir verified in Task 9 → … .
  - selection: no `--harness` args → all detected; with args → exactly those (unknown name → error listing valid names; undetected-but-named → install + NOTE).
  - keep the PATH NOTE and the global-instructions NOTE (now phrased "apark section").

- [ ] **Step 4: Test passes** — `bash tests/test_install.sh` → PASS. Also run `./install.sh` for real and confirm your live symlinks: `ls -l ~/.bin/apark ~/.claude/commands/park.md`.

- [ ] **Step 5: Commit** — `git commit -am "Install per detected harness with --harness override"`

### Task 11: Docs sync + follow-ups

**Files:**
- Modify: `docs/superpowers/specs/2026-07-29-multi-harness-apark-design.md` (expectations table → verified table from this plan's header)
- Modify (dotfiles repo): `~/git/dotfiles/.claude/CLAUDE.md` (ccpark section → apark: new name, `--harness`, note the tool now spans claude/opencode/codex/pi)

**Interfaces:** none (documentation).

- [ ] **Step 1:** Replace the spec's per-harness expectations table with the verified facts; note "verified 2026-07-29". Also update the spec's adapter-interface table to the implemented shape: `find_session(session_id) -> bool` and `extract_metadata(session_id)` (the path-centric `find_transcript(...)`/`extract_metadata(path)` didn't fit SQLite-backed harnesses).
- [ ] **Step 2:** `git commit -am "Update spec with verified harness facts"` (ccpark repo).
- [ ] **Step 3:** Edit the dotfiles CLAUDE.md ccpark section: `ccpark`→`apark`, `~/.ccpark/ccpark.db`→`~/.apark/apark.db`, mention `--harness` and multi-harness scope. `git -C ~/git/dotfiles add .claude/CLAUDE.md && git -C ~/git/dotfiles commit -m "CLAUDE.md: ccpark is now apark (multi-harness)"`.
- [ ] **Step 4:** Full final check: `python3 -m pytest -q && bash tests/test_install.sh` → all PASS.
