# ccpark Session Tracker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `ccpark`, a zero-dependency Python CLI backed by SQLite that lets me park Claude Code sessions waiting on external actions and find/resume them days later.

**Architecture:** A single importable module `ccpark.py` holds a thin SQLite data layer, a transcript metadata extractor, pure query/mutation functions, and an argparse CLI on top. Claude Code drives the same CLI over Bash (plus `/park` and `/waiting` slash commands). One SQLite DB at `~/.ccpark/ccpark.db` is the single source of truth.

**Tech Stack:** Python 3 standard library only at runtime (`sqlite3`, `argparse`, `json`, `glob`, `datetime`, `os`, `shlex`). `pytest` is the sole dev-time tool.

## Global Constraints

- **Zero third-party runtime dependencies.** Standard library only. `pytest` is dev-time only; if missing, install with `pip install --user pytest`.
- **DB path:** default `~/.ccpark/ccpark.db`; overridable via `CCPARK_DB` env var. Directory + DB created lazily on first `connect()`.
- **Schema version:** `PRAGMA user_version = 1`.
- **Status enum:** exactly `waiting` | `active` | `done`; default `waiting`.
- **Dates:** stored/parsed as ISO `YYYY-MM-DD`. Timestamps as ISO 8601 seconds.
- **Title precedence:** `custom-title` overrides `ai-title`.
- **No AI-attribution git trailers** (per user CLAUDE.md). Commit messages are plain.
- **Run tests from repo root:** `cd ~/git/ccpark && python3 -m pytest`.
- **Repo root:** `~/git/ccpark`. All paths below are relative to it unless absolute.

---

## File Structure

- `ccpark.py` — the entire CLI + library (single file, sectioned: DB layer → extraction → mutations → queries → CLI).
- `conftest.py` — empty; makes `import ccpark` work under `python3 -m pytest`.
- `tests/test_db.py` — DB layer + schema tests.
- `tests/test_extract.py` — transcript metadata extraction + current-session detection.
- `tests/test_mutations.py` — add/upsert, edit, done, rm, resolve_ref.
- `tests/test_queries.py` — list ordering/filtering, find, flag computation.
- `tests/test_cli.py` — end-to-end `main(argv)` behavior + formatting + resume command.
- `tests/fixtures/sample.jsonl` — a synthetic transcript for extraction tests.
- `commands/park.md`, `commands/waiting.md` — slash command sources (symlinked into `~/.claude/commands/`).
- `docs/superpowers/specs/2026-07-16-ccpark-session-tracker-design.md` — the approved spec (already committed).

---

## Task 1: Project scaffold + SQLite data layer

**Files:**
- Create: `ccpark.py`
- Create: `conftest.py`
- Create: `tests/test_db.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `db_path() -> str`
  - `connect(path: str | None = None) -> sqlite3.Connection` (Row factory, dir+schema created, `user_version=1`, idempotent)
  - `now_iso() -> str`
  - Module constants `SCHEMA_VERSION = 1`, `SCHEMA` (DDL string), `PROJECTS_DIR`, `DB_ENV = "CCPARK_DB"`

- [ ] **Step 1: Create `conftest.py`** (empty file so `import ccpark` resolves from repo root)

```python
# ensures repo root is importable when running `python3 -m pytest`
```

- [ ] **Step 2: Write the failing test** — `tests/test_db.py`

```python
import sqlite3
import ccpark


def test_connect_creates_db_and_schema(tmp_path):
    db = tmp_path / "t.db"
    conn = ccpark.connect(str(db))
    assert db.exists()
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(sessions)")}
    assert {"id", "session_id", "cwd", "project", "title", "last_prompt",
            "git_branch", "pr_number", "pr_url", "note", "recap", "status",
            "check_back", "tags", "created_at", "updated_at"} <= cols


def test_user_version_set(tmp_path):
    conn = ccpark.connect(str(tmp_path / "t.db"))
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 1


def test_connect_is_idempotent(tmp_path):
    db = str(tmp_path / "t.db")
    ccpark.connect(db).execute(
        "INSERT INTO sessions (session_id, cwd, status, created_at, updated_at)"
        " VALUES ('s1','/tmp','waiting','2026-01-01T00:00:00','2026-01-01T00:00:00')")
    conn2 = ccpark.connect(db)  # reconnect must not wipe or error
    assert conn2.execute("SELECT count(*) FROM sessions").fetchone()[0] == 1


def test_db_path_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("CCPARK_DB", str(tmp_path / "custom.db"))
    assert ccpark.db_path() == str(tmp_path / "custom.db")
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd ~/git/ccpark && python3 -m pytest tests/test_db.py -v`
Expected: FAIL — `AttributeError: module 'ccpark' has no attribute 'connect'`

- [ ] **Step 4: Write minimal implementation** — create `ccpark.py`

```python
#!/usr/bin/env python3
"""ccpark — park Claude Code sessions and resume them later."""
import argparse
import datetime
import glob
import json
import os
import shlex
import sqlite3
import sys

DB_ENV = "CCPARK_DB"
DEFAULT_DB = "~/.ccpark/ccpark.db"
PROJECTS_DIR = os.path.expanduser("~/.claude/projects")
SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT    NOT NULL UNIQUE,
    cwd          TEXT    NOT NULL,
    project      TEXT,
    title        TEXT,
    last_prompt  TEXT,
    git_branch   TEXT,
    pr_number    INTEGER,
    pr_url       TEXT,
    note         TEXT,
    recap        TEXT,
    status       TEXT    NOT NULL DEFAULT 'waiting'
                         CHECK (status IN ('waiting','active','done')),
    check_back   TEXT,
    tags         TEXT,
    created_at   TEXT    NOT NULL,
    updated_at   TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_status     ON sessions(status);
CREATE INDEX IF NOT EXISTS idx_sessions_check_back ON sessions(check_back);
CREATE INDEX IF NOT EXISTS idx_sessions_project    ON sessions(project);
"""


def db_path():
    return os.environ.get(DB_ENV) or os.path.expanduser(DEFAULT_DB)


def connect(path=None):
    path = path or db_path()
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
    return conn


def now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd ~/git/ccpark && python3 -m pytest tests/test_db.py -v`
Expected: PASS (4 passed)

- [ ] **Step 6: Commit**

```bash
cd ~/git/ccpark
git add ccpark.py conftest.py tests/test_db.py
git commit -m "Add ccpark SQLite data layer and schema"
```

---

## Task 2: Transcript metadata extraction + current-session detection

**Files:**
- Modify: `ccpark.py` (append functions)
- Create: `tests/fixtures/sample.jsonl`
- Create: `tests/test_extract.py`

**Interfaces:**
- Consumes: `PROJECTS_DIR`.
- Produces:
  - `find_transcript(session_id, projects_dir=PROJECTS_DIR) -> str | None`
  - `extract_metadata(session_id, projects_dir=PROJECTS_DIR) -> dict` — keys present only when found: `session_id`, `cwd`, `project`, `title`, `last_prompt`, `git_branch`, `pr_number`, `pr_url`
  - `detect_current_session(projects_dir=PROJECTS_DIR) -> str | None`

- [ ] **Step 1: Create fixture** — `tests/fixtures/sample.jsonl` (one JSON object per line; note the deliberate malformed line and the custom-title-after-ai-title ordering)

```jsonl
{"type":"user","cwd":"/home/me/git/repo-old","gitBranch":"main"}
{"type":"ai-title","aiTitle":"First title","sessionId":"sess-1"}
{"type":"user","cwd":"/home/me/git/regional-api-gateway","gitBranch":"feat/x"}
not valid json at all
{"type":"last-prompt","lastPrompt":"did http2 share the pool?"}
{"type":"pr-link","prNumber":68,"prUrl":"https://github.com/org/repo/pull/68"}
{"type":"custom-title","customTitle":"pool-sizing-investigation"}
```

- [ ] **Step 2: Write the failing test** — `tests/test_extract.py`

```python
import os
import shutil
import ccpark

FIXT = os.path.join(os.path.dirname(__file__), "fixtures", "sample.jsonl")


def _projects_with(tmp_path, session_id):
    """Copy the fixture into a fake projects dir as <session_id>.jsonl."""
    proj = tmp_path / "projects" / "-home-me-git-regional-api-gateway"
    proj.mkdir(parents=True)
    shutil.copy(FIXT, proj / f"{session_id}.jsonl")
    return str(tmp_path / "projects")


def test_find_transcript(tmp_path):
    pdir = _projects_with(tmp_path, "sess-1")
    assert ccpark.find_transcript("sess-1", pdir).endswith("sess-1.jsonl")
    assert ccpark.find_transcript("nope", pdir) is None


def test_extract_metadata_last_value_wins_and_title_precedence(tmp_path):
    pdir = _projects_with(tmp_path, "sess-1")
    md = ccpark.extract_metadata("sess-1", pdir)
    assert md["cwd"] == "/home/me/git/regional-api-gateway"
    assert md["project"] == "regional-api-gateway"
    assert md["git_branch"] == "feat/x"
    assert md["title"] == "pool-sizing-investigation"  # custom beats ai
    assert md["last_prompt"] == "did http2 share the pool?"
    assert md["pr_number"] == 68
    assert md["pr_url"].endswith("/pull/68")


def test_extract_metadata_missing_transcript_returns_minimal(tmp_path):
    md = ccpark.extract_metadata("ghost", str(tmp_path / "projects"))
    assert md == {"session_id": "ghost"}


def test_detect_current_session_picks_newest(tmp_path):
    proj = tmp_path / "projects" / "-home-me-git-repo"
    proj.mkdir(parents=True)
    (proj / "old.jsonl").write_text("{}\n")
    newer = proj / "new.jsonl"
    newer.write_text("{}\n")
    os.utime(proj / "old.jsonl", (1000, 1000))
    os.utime(newer, (2000, 2000))
    assert ccpark.detect_current_session(str(tmp_path / "projects")) == "new"
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd ~/git/ccpark && python3 -m pytest tests/test_extract.py -v`
Expected: FAIL — `AttributeError: module 'ccpark' has no attribute 'find_transcript'`

- [ ] **Step 4: Write minimal implementation** — append to `ccpark.py`

```python
def find_transcript(session_id, projects_dir=PROJECTS_DIR):
    matches = glob.glob(os.path.join(projects_dir, "*", f"{session_id}.jsonl"))
    return matches[0] if matches else None


def extract_metadata(session_id, projects_dir=PROJECTS_DIR):
    md = {"session_id": session_id}
    path = find_transcript(session_id, projects_dir)
    if not path:
        return md
    cwd = git_branch = ai_title = custom_title = last_prompt = None
    pr_number = pr_url = None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if d.get("cwd"):
                cwd = d["cwd"]
            if d.get("gitBranch"):
                git_branch = d["gitBranch"]
            t = d.get("type")
            if t == "ai-title" and d.get("aiTitle"):
                ai_title = d["aiTitle"]
            elif t == "custom-title" and d.get("customTitle"):
                custom_title = d["customTitle"]
            elif t == "last-prompt" and d.get("lastPrompt"):
                last_prompt = d["lastPrompt"]
            elif t == "pr-link":
                pr_number = d.get("prNumber", pr_number)
                pr_url = d.get("prUrl", pr_url)
    if cwd:
        md["cwd"] = cwd
        md["project"] = os.path.basename(cwd.rstrip("/"))
    if git_branch:
        md["git_branch"] = git_branch
    title = custom_title or ai_title
    if title:
        md["title"] = title
    if last_prompt:
        md["last_prompt"] = last_prompt
    if pr_number is not None:
        md["pr_number"] = pr_number
    if pr_url:
        md["pr_url"] = pr_url
    return md


def detect_current_session(projects_dir=PROJECTS_DIR):
    files = glob.glob(os.path.join(projects_dir, "*", "*.jsonl"))
    if not files:
        return None
    latest = max(files, key=os.path.getmtime)
    return os.path.splitext(os.path.basename(latest))[0]
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd ~/git/ccpark && python3 -m pytest tests/test_extract.py -v`
Expected: PASS (5 passed)

- [ ] **Step 6: Commit**

```bash
cd ~/git/ccpark
git add ccpark.py tests/test_extract.py tests/fixtures/sample.jsonl
git commit -m "Add transcript metadata extraction and current-session detection"
```

---

## Task 3: Write operations — add/upsert, resolve_ref, edit, done, rm

**Files:**
- Modify: `ccpark.py` (append functions)
- Create: `tests/test_mutations.py`

**Interfaces:**
- Consumes: `connect`, `now_iso`, `extract_metadata`, `PROJECTS_DIR`.
- Produces:
  - `resolve_ref(conn, ref) -> sqlite3.Row | None` — numeric `ref` → by `id`; else exact `session_id`, else unique `session_id` prefix.
  - `add_session(conn, session_id, *, cwd=None, note=None, recap=None, status=None, check_back=None, tags=None, projects_dir=PROJECTS_DIR, auto=True) -> sqlite3.Row` — upsert on `session_id`, preserves `id`, leaves unsupplied fields untouched, refreshes auto-metadata when available. Raises `ValueError` on bad date or missing cwd for a new row.
  - `edit_session(conn, ref, *, note=_UNSET, status=_UNSET, check_back=_UNSET, tags=_UNSET, recap=_UNSET) -> sqlite3.Row`
  - `mark_done(conn, ref) -> sqlite3.Row`
  - `remove(conn, ref) -> bool`
  - Sentinel `_UNSET`

- [ ] **Step 1: Write the failing test** — `tests/test_mutations.py`

```python
import pytest
import ccpark


@pytest.fixture
def conn(tmp_path):
    return ccpark.connect(str(tmp_path / "t.db"))


def test_add_new_row_requires_cwd(conn):
    with pytest.raises(ValueError):
        ccpark.add_session(conn, "s1", auto=False)  # no transcript, no cwd


def test_add_and_defaults(conn):
    row = ccpark.add_session(conn, "s1", cwd="/tmp/proj", note="waiting PR", auto=False)
    assert row["id"] == 1
    assert row["status"] == "waiting"
    assert row["project"] is None  # auto=False, no extraction
    assert row["note"] == "waiting PR"
    assert row["created_at"] and row["updated_at"]


def test_add_upserts_preserving_id_and_untouched_fields(conn):
    ccpark.add_session(conn, "s1", cwd="/tmp/proj", note="first", recap="r1", auto=False)
    row = ccpark.add_session(conn, "s1", cwd="/tmp/proj", note="second", auto=False)
    assert row["id"] == 1              # same handle
    assert row["note"] == "second"     # updated
    assert row["recap"] == "r1"        # untouched, not clobbered to NULL
    assert conn.execute("SELECT count(*) FROM sessions").fetchone()[0] == 1


def test_add_validates_check_back(conn):
    with pytest.raises(ValueError):
        ccpark.add_session(conn, "s1", cwd="/tmp", check_back="not-a-date", auto=False)


def test_add_stores_tags_joined(conn):
    row = ccpark.add_session(conn, "s1", cwd="/tmp", tags=["infra", "blocked"], auto=False)
    assert row["tags"] == "infra,blocked"


def test_resolve_ref_by_id_and_session_id_and_prefix(conn):
    ccpark.add_session(conn, "abc-123-def", cwd="/tmp", auto=False)
    assert ccpark.resolve_ref(conn, 1)["session_id"] == "abc-123-def"
    assert ccpark.resolve_ref(conn, "abc-123-def")["id"] == 1
    assert ccpark.resolve_ref(conn, "abc-123")["id"] == 1   # unique prefix
    assert ccpark.resolve_ref(conn, "zzz") is None


def test_edit_updates_only_supplied(conn):
    ccpark.add_session(conn, "s1", cwd="/tmp", note="n", recap="r", auto=False)
    row = ccpark.edit_session(conn, 1, note="n2")
    assert row["note"] == "n2"
    assert row["recap"] == "r"


def test_mark_done_and_remove(conn):
    ccpark.add_session(conn, "s1", cwd="/tmp", auto=False)
    assert ccpark.mark_done(conn, 1)["status"] == "done"
    assert ccpark.remove(conn, 1) is True
    assert ccpark.remove(conn, 1) is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ~/git/ccpark && python3 -m pytest tests/test_mutations.py -v`
Expected: FAIL — `AttributeError: module 'ccpark' has no attribute 'add_session'`

- [ ] **Step 3: Write minimal implementation** — append to `ccpark.py`

```python
_UNSET = object()


def _validate_date(s):
    datetime.date.fromisoformat(s)  # raises ValueError on bad format


def resolve_ref(conn, ref):
    ref = str(ref)
    if ref.isdigit():
        return conn.execute("SELECT * FROM sessions WHERE id=?", (int(ref),)).fetchone()
    row = conn.execute("SELECT * FROM sessions WHERE session_id=?", (ref,)).fetchone()
    if row:
        return row
    rows = conn.execute("SELECT * FROM sessions WHERE session_id LIKE ?",
                        (ref + "%",)).fetchall()
    return rows[0] if len(rows) == 1 else None


def add_session(conn, session_id, *, cwd=None, note=None, recap=None,
                status=None, check_back=None, tags=None,
                projects_dir=PROJECTS_DIR, auto=True):
    if check_back is not None:
        _validate_date(check_back)
    md = extract_metadata(session_id, projects_dir) if auto else {}
    resolved_cwd = cwd or md.get("cwd")
    tags_val = ",".join(tags) if tags else None
    now = now_iso()
    existing = conn.execute("SELECT * FROM sessions WHERE session_id=?",
                            (session_id,)).fetchone()
    if existing is None:
        if not resolved_cwd:
            raise ValueError("cwd is required (no transcript found); pass cwd")
        conn.execute(
            """INSERT INTO sessions
               (session_id, cwd, project, title, last_prompt, git_branch,
                pr_number, pr_url, note, recap, status, check_back, tags,
                created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (session_id, resolved_cwd, md.get("project"), md.get("title"),
             md.get("last_prompt"), md.get("git_branch"), md.get("pr_number"),
             md.get("pr_url"), note, recap, status or "waiting", check_back,
             tags_val, now, now))
    else:
        sets, vals = [], []

        def set_if(col, val):
            if val is not None:
                sets.append(f"{col}=?")
                vals.append(val)

        if resolved_cwd:
            set_if("cwd", resolved_cwd)
        set_if("project", md.get("project"))
        set_if("title", md.get("title"))
        set_if("last_prompt", md.get("last_prompt"))
        set_if("git_branch", md.get("git_branch"))
        set_if("pr_number", md.get("pr_number"))
        set_if("pr_url", md.get("pr_url"))
        set_if("note", note)
        set_if("recap", recap)
        set_if("status", status)
        set_if("check_back", check_back)
        set_if("tags", tags_val)
        sets.append("updated_at=?")
        vals.append(now)
        vals.append(session_id)
        conn.execute(f"UPDATE sessions SET {', '.join(sets)} WHERE session_id=?", vals)
    conn.commit()
    return conn.execute("SELECT * FROM sessions WHERE session_id=?",
                        (session_id,)).fetchone()


def edit_session(conn, ref, *, note=_UNSET, status=_UNSET, check_back=_UNSET,
                 tags=_UNSET, recap=_UNSET):
    row = resolve_ref(conn, ref)
    if row is None:
        raise KeyError(ref)
    if check_back is not _UNSET and check_back is not None:
        _validate_date(check_back)
    sets, vals = [], []

    def upd(col, val, transform=lambda x: x):
        if val is not _UNSET:
            sets.append(f"{col}=?")
            vals.append(transform(val))

    upd("note", note)
    upd("recap", recap)
    upd("status", status)
    upd("check_back", check_back)
    upd("tags", tags, lambda t: ",".join(t) if t else None)
    if not sets:
        return row
    sets.append("updated_at=?")
    vals.append(now_iso())
    vals.append(row["id"])
    conn.execute(f"UPDATE sessions SET {', '.join(sets)} WHERE id=?", vals)
    conn.commit()
    return resolve_ref(conn, row["id"])


def mark_done(conn, ref):
    return edit_session(conn, ref, status="done")


def remove(conn, ref):
    row = resolve_ref(conn, ref)
    if row is None:
        return False
    conn.execute("DELETE FROM sessions WHERE id=?", (row["id"],))
    conn.commit()
    return True
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ~/git/ccpark && python3 -m pytest tests/test_mutations.py -v`
Expected: PASS (8 passed)

- [ ] **Step 5: Commit**

```bash
cd ~/git/ccpark
git add ccpark.py tests/test_mutations.py
git commit -m "Add session write operations: add/upsert, edit, done, rm, resolve_ref"
```

---

## Task 4: Query operations — flag, list, find

**Files:**
- Modify: `ccpark.py` (append functions)
- Create: `tests/test_queries.py`

**Interfaces:**
- Consumes: `connect`, `add_session`.
- Produces:
  - `compute_flag(check_back, today) -> str` — `"OVERDUE"` (past), `"DUE"` (today), `""` otherwise/None.
  - `list_sessions(conn, *, status="waiting", all=False, repo=None, due=False, today=None) -> list[sqlite3.Row]` — filters, then ordered overdue → due → future-dated (asc) → undated (updated_at desc).
  - `find_sessions(conn, query) -> list[sqlite3.Row]` — case-insensitive substring over title/note/recap/last_prompt/project/tags, same ordering.
  - `_rank_key(row, today)` (internal ordering helper)

- [ ] **Step 1: Write the failing test** — `tests/test_queries.py`

```python
import datetime
import pytest
import ccpark

TODAY = datetime.date(2026, 7, 16)


@pytest.fixture
def conn(tmp_path):
    return ccpark.connect(str(tmp_path / "t.db"))


def test_compute_flag():
    assert ccpark.compute_flag("2026-07-10", TODAY) == "OVERDUE"
    assert ccpark.compute_flag("2026-07-16", TODAY) == "DUE"
    assert ccpark.compute_flag("2026-07-20", TODAY) == ""
    assert ccpark.compute_flag(None, TODAY) == ""


def test_list_defaults_to_waiting_only(conn):
    ccpark.add_session(conn, "s1", cwd="/tmp/a", auto=False)
    ccpark.add_session(conn, "s2", cwd="/tmp/b", status="done", auto=False)
    rows = ccpark.list_sessions(conn, today=TODAY)
    assert [r["session_id"] for r in rows] == ["s1"]


def test_list_ordering_overdue_then_due_then_future_then_undated(conn):
    ccpark.add_session(conn, "undated", cwd="/tmp/u", auto=False)
    ccpark.add_session(conn, "future", cwd="/tmp/f", check_back="2026-07-20", auto=False)
    ccpark.add_session(conn, "due", cwd="/tmp/d", check_back="2026-07-16", auto=False)
    ccpark.add_session(conn, "overdue", cwd="/tmp/o", check_back="2026-07-10", auto=False)
    order = [r["session_id"] for r in ccpark.list_sessions(conn, today=TODAY)]
    assert order == ["overdue", "due", "future", "undated"]


def test_list_repo_and_due_and_all_filters(conn):
    ccpark.add_session(conn, "s1", cwd="/home/me/regional-api-gateway", auto=False)
    ccpark.add_session(conn, "s2", cwd="/home/me/dms", check_back="2026-07-10", auto=False)
    ccpark.add_session(conn, "s3", cwd="/home/me/dms", status="done", auto=False)
    # project is only set via extraction; set it directly for filter test
    conn.execute("UPDATE sessions SET project='regional-api-gateway' WHERE session_id='s1'")
    conn.execute("UPDATE sessions SET project='dms' WHERE session_id IN ('s2','s3')")
    conn.commit()
    assert [r["session_id"] for r in ccpark.list_sessions(conn, repo="regional", today=TODAY)] == ["s1"]
    assert [r["session_id"] for r in ccpark.list_sessions(conn, due=True, today=TODAY)] == ["s2"]
    assert len(ccpark.list_sessions(conn, all=True, today=TODAY)) == 3


def test_find_matches_across_columns_case_insensitive(conn):
    ccpark.add_session(conn, "s1", cwd="/tmp", note="waiting on POOL sizing", auto=False)
    ccpark.add_session(conn, "s2", cwd="/tmp2", recap="metrics landed", auto=False)
    assert [r["session_id"] for r in ccpark.find_sessions(conn, "pool")] == ["s1"]
    assert [r["session_id"] for r in ccpark.find_sessions(conn, "METRICS")] == ["s2"]
    assert ccpark.find_sessions(conn, "nomatch") == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ~/git/ccpark && python3 -m pytest tests/test_queries.py -v`
Expected: FAIL — `AttributeError: module 'ccpark' has no attribute 'compute_flag'`

- [ ] **Step 3: Write minimal implementation** — append to `ccpark.py`

```python
def compute_flag(check_back, today):
    if not check_back:
        return ""
    d = datetime.date.fromisoformat(check_back)
    if d < today:
        return "OVERDUE"
    if d == today:
        return "DUE"
    return ""


def _rank_key(row, today):
    cb = row["check_back"]
    if cb:
        d = datetime.date.fromisoformat(cb)
        rank = 0 if d < today else (1 if d == today else 2)
        return (rank, cb)
    return (3, "9999-99-99")


def _ordered(rows, today):
    rows = list(rows)
    rows.sort(key=lambda r: r["updated_at"], reverse=True)  # tie-break newest first
    rows.sort(key=lambda r: _rank_key(r, today))            # stable primary sort
    return rows


def list_sessions(conn, *, status="waiting", all=False, repo=None, due=False, today=None):
    today = today or datetime.date.today()
    clauses, params = [], []
    if not all:
        clauses.append("status=?")
        params.append(status)
    if repo:
        clauses.append("LOWER(project) LIKE ?")
        params.append(f"%{repo.lower()}%")
    q = "SELECT * FROM sessions"
    if clauses:
        q += " WHERE " + " AND ".join(clauses)
    rows = conn.execute(q, params).fetchall()
    if due:
        rows = [r for r in rows if compute_flag(r["check_back"], today) in ("OVERDUE", "DUE")]
    return _ordered(rows, today)


def find_sessions(conn, query):
    cols = ["title", "note", "recap", "last_prompt", "project", "tags"]
    where = " OR ".join(f"LOWER(COALESCE({c},'')) LIKE ?" for c in cols)
    like = f"%{query.lower()}%"
    rows = conn.execute(f"SELECT * FROM sessions WHERE {where}", [like] * len(cols)).fetchall()
    return _ordered(rows, datetime.date.today())
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ~/git/ccpark && python3 -m pytest tests/test_queries.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```bash
cd ~/git/ccpark
git add ccpark.py tests/test_queries.py
git commit -m "Add query operations: flag computation, list ordering/filters, find"
```

---

## Task 5: CLI — argparse, formatting, resume, main

**Files:**
- Modify: `ccpark.py` (append CLI section + `__main__` guard)
- Create: `tests/test_cli.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `resume_command(row) -> str` → `cd <quoted cwd> && claude -r <session_id>`
  - `_age(updated_at, today) -> str` → `"today"` / `"Nd ago"` / `""`
  - `format_row(row, today) -> str` — one-line list row.
  - `build_parser() -> argparse.ArgumentParser`
  - `main(argv=None) -> int`
  - Subcommands: `add`, `list`, `find`, `show`, `resume`, `done`, `rm`, `edit`.

- [ ] **Step 1: Write the failing test** — `tests/test_cli.py`

```python
import datetime
import pytest
import ccpark

TODAY = datetime.date(2026, 7, 16)


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("CCPARK_DB", str(path))
    return str(path)


def test_resume_command_quotes_cwd(db):
    conn = ccpark.connect(db)
    row = ccpark.add_session(conn, "sess-9", cwd="/home/me/my repo", auto=False)
    assert ccpark.resume_command(row) == "cd '/home/me/my repo' && claude -r sess-9"


def test_age():
    assert ccpark._age("2026-07-16T09:00:00", TODAY) == "today"
    assert ccpark._age("2026-07-13T09:00:00", TODAY) == "3d ago"


def test_main_add_then_list(db, capsys):
    assert ccpark.main(["add", "s1", "--cwd", "/tmp/proj", "--note", "waiting PR"]) == 0
    capsys.readouterr()
    assert ccpark.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "#1" in out and "waiting PR" in out


def test_main_add_reads_recap_from_stdin(db, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("line1\nline2\n"))
    ccpark.main(["add", "s1", "--cwd", "/tmp", "--recap", "-"])
    conn = ccpark.connect(db)
    assert ccpark.resolve_ref(conn, "s1")["recap"] == "line1\nline2"


def test_main_resume_print(db, capsys):
    ccpark.main(["add", "s1", "--cwd", "/tmp/proj"])
    capsys.readouterr()
    assert ccpark.main(["resume", "1", "--print"]) == 0
    assert "claude -r s1" in capsys.readouterr().out


def test_main_done_and_find(db, capsys):
    ccpark.main(["add", "s1", "--cwd", "/tmp", "--note", "pool sizing"])
    ccpark.main(["done", "1"])
    capsys.readouterr()
    ccpark.main(["find", "pool"])
    assert "#1" in capsys.readouterr().out


def test_main_unknown_ref_errors(db, capsys):
    assert ccpark.main(["show", "999"]) == 1
    assert "not found" in capsys.readouterr().err.lower()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ~/git/ccpark && python3 -m pytest tests/test_cli.py -v`
Expected: FAIL — `AttributeError: module 'ccpark' has no attribute 'resume_command'`

- [ ] **Step 3: Write minimal implementation** — append to `ccpark.py`

```python
# ---------------------------------------------------------------- formatting

def _age(updated_at, today):
    try:
        d = datetime.date.fromisoformat(updated_at[:10])
    except ValueError:
        return ""
    days = (today - d).days
    return "today" if days == 0 else f"{days}d ago"


def format_row(row, today):
    flag = compute_flag(row["check_back"], today)
    note = (row["note"] or "").replace("\n", " ")
    if len(note) > 40:
        note = note[:37] + "..."
    when = row["check_back"] or _age(row["updated_at"], today)
    project = (row["project"] or "")[:20]
    return f"{flag:<7} #{row['id']:<4} {project:<20} {note:<40} {row['status']:<8} {when}"


def resume_command(row):
    return f"cd {shlex.quote(row['cwd'])} && claude -r {row['session_id']}"


def _print_rows(rows, today):
    if not rows:
        print("(none)")
        return
    for r in rows:
        print(format_row(r, today))


# ---------------------------------------------------------------- handlers

def _read_recap(value):
    if value == "-":
        return sys.stdin.read().strip()
    return value


def cmd_add(args, conn):
    session_id = args.session_id or detect_current_session()
    if not session_id:
        print("No session id given and no current session found.", file=sys.stderr)
        return 1
    recap = _read_recap(args.recap) if args.recap is not None else None
    if args.session_id is None:
        md = extract_metadata(session_id)
        print(f'Using most recent session: "{md.get("title", session_id)}"'
              f' ({session_id}) in {md.get("cwd", "?")}')
    try:
        row = add_session(conn, session_id, cwd=args.cwd, note=args.note,
                          recap=recap, status=args.status,
                          check_back=args.check_back, tags=args.tag)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"Parked #{row['id']} {row['project'] or row['session_id']}"
          f" ({row['status']}).")
    return 0


def cmd_list(args, conn):
    today = datetime.date.today()
    rows = list_sessions(conn, status=args.status, all=args.all,
                         repo=args.repo, due=args.due, today=today)
    _print_rows(rows, today)
    return 0


def cmd_find(args, conn):
    _print_rows(find_sessions(conn, args.query), datetime.date.today())
    return 0


def cmd_show(args, conn):
    row = resolve_ref(conn, args.ref)
    if row is None:
        print(f"error: session {args.ref} not found", file=sys.stderr)
        return 1
    for k in row.keys():
        print(f"{k:>12}: {row[k]}")
    print(f"{'resume':>12}: {resume_command(row)}")
    return 0


def cmd_resume(args, conn):
    row = resolve_ref(conn, args.ref)
    if row is None:
        print(f"error: session {args.ref} not found", file=sys.stderr)
        return 1
    cmd = resume_command(row)
    if args.print:
        print(cmd)
        return 0
    if not os.path.isdir(row["cwd"]):
        print(f"cwd missing; run manually:\n{cmd}", file=sys.stderr)
        return 1
    os.chdir(row["cwd"])
    try:
        os.execvp("claude", ["claude", "-r", row["session_id"]])
    except FileNotFoundError:
        print(f"claude not found; run manually:\n{cmd}", file=sys.stderr)
        return 1


def cmd_done(args, conn):
    if resolve_ref(conn, args.ref) is None:
        print(f"error: session {args.ref} not found", file=sys.stderr)
        return 1
    mark_done(conn, args.ref)
    print(f"Marked #{args.ref} done.")
    return 0


def cmd_rm(args, conn):
    if remove(conn, args.ref):
        print(f"Removed {args.ref}.")
        return 0
    print(f"error: session {args.ref} not found", file=sys.stderr)
    return 1


def cmd_edit(args, conn):
    kwargs = {}
    if args.note is not None:
        kwargs["note"] = args.note
    if args.status is not None:
        kwargs["status"] = args.status
    if args.check_back is not None:
        kwargs["check_back"] = args.check_back
    if args.tag is not None:
        kwargs["tags"] = args.tag
    if args.recap is not None:
        kwargs["recap"] = _read_recap(args.recap)
    try:
        row = edit_session(conn, args.ref, **kwargs)
    except KeyError:
        print(f"error: session {args.ref} not found", file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"Updated #{row['id']}.")
    return 0


# ---------------------------------------------------------------- parser

def build_parser():
    p = argparse.ArgumentParser(prog="ccpark",
                                description="Park Claude Code sessions and resume them later.")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="park (or re-park) a session")
    a.add_argument("session_id", nargs="?")
    a.add_argument("--cwd")
    a.add_argument("--note")
    a.add_argument("--status", choices=["waiting", "active", "done"])
    a.add_argument("--check-back", dest="check_back", metavar="YYYY-MM-DD")
    a.add_argument("--recap", help="text, or '-' to read stdin")
    a.add_argument("--tag", action="append")
    a.set_defaults(func=cmd_add)

    ls = sub.add_parser("list", help="list parked sessions")
    ls.add_argument("--all", action="store_true")
    ls.add_argument("--status", default="waiting", choices=["waiting", "active", "done"])
    ls.add_argument("--repo")
    ls.add_argument("--due", action="store_true")
    ls.set_defaults(func=cmd_list)

    f = sub.add_parser("find", help="search parked sessions")
    f.add_argument("query")
    f.set_defaults(func=cmd_find)

    sh = sub.add_parser("show", help="show one session in full")
    sh.add_argument("ref")
    sh.set_defaults(func=cmd_show)

    r = sub.add_parser("resume", help="resume a session (cd + claude -r)")
    r.add_argument("ref")
    r.add_argument("--print", action="store_true")
    r.set_defaults(func=cmd_resume)

    d = sub.add_parser("done", help="mark a session done")
    d.add_argument("ref")
    d.set_defaults(func=cmd_done)

    rm = sub.add_parser("rm", help="delete a session")
    rm.add_argument("ref")
    rm.set_defaults(func=cmd_rm)

    e = sub.add_parser("edit", help="edit a parked session")
    e.add_argument("ref")
    e.add_argument("--note")
    e.add_argument("--status", choices=["waiting", "active", "done"])
    e.add_argument("--check-back", dest="check_back", metavar="YYYY-MM-DD")
    e.add_argument("--recap")
    e.add_argument("--tag", action="append")
    e.set_defaults(func=cmd_edit)

    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    conn = connect()
    try:
        return args.func(args, conn)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ~/git/ccpark && python3 -m pytest tests/test_cli.py -v`
Expected: PASS (7 passed)

- [ ] **Step 5: Run the full suite**

Run: `cd ~/git/ccpark && python3 -m pytest -v`
Expected: PASS (all tests across the 5 files)

- [ ] **Step 6: Commit**

```bash
cd ~/git/ccpark
git add ccpark.py tests/test_cli.py
git commit -m "Add ccpark CLI: argparse subcommands, formatting, resume, main"
```

---

## Task 6: Install + Claude Code integration

**Files:**
- Create: `commands/park.md`
- Create: `commands/waiting.md`
- Modify: `~/git/dotfiles/.claude/CLAUDE.md` (append integration section)
- Create symlinks: `~/.bin/ccpark`, `~/.claude/commands/park.md`, `~/.claude/commands/waiting.md`

**Interfaces:**
- Consumes: the finished `ccpark.py`.
- Produces: an installed `ccpark` on `PATH`, two slash commands, and a CLAUDE.md block that teaches any CC session the workflow.

- [ ] **Step 1: Make the script executable and symlink onto PATH**

```bash
chmod +x ~/git/ccpark/ccpark.py
ln -sf ~/git/ccpark/ccpark.py ~/.bin/ccpark
```

- [ ] **Step 2: Smoke-test the installed CLI end to end**

```bash
ccpark --help
ccpark add smoke-test-1 --cwd /tmp --note "install smoke test"
ccpark list
ccpark resume 1 --print          # should print: cd /tmp && claude -r smoke-test-1
ccpark rm 1
```

Expected: help text prints; `add` reports `Parked #1`; `list` shows the row; `resume --print` prints the resume command; `rm` removes it. (`rm` deletes directly with no confirmation prompt — deliberate, so CC can call it non-interactively.)

- [ ] **Step 3: Create `commands/park.md`**

```markdown
---
description: Park the current Claude Code session in ccpark (waiting on an external action)
---

Park the CURRENT session so I can resume it later. Steps:

1. Determine THIS session's id: it is the directory name in your scratchpad path,
   and equivalently the most-recently-written `*.jsonl` under
   `~/.claude/projects/`. Use `ccpark`'s own detection by running the command
   WITHOUT a session id if you are unsure.
2. Draft a concise recap of where this session stands — 3-6 bullets covering
   what was done, what it is blocked on, and the next steps. Base it on this
   conversation.
3. Show me the recap draft and let me edit or approve it.
4. On approval, park it:

   printf '%s' "<final recap text>" | ccpark add <session-id> \
     --note "$ARGUMENTS" --recap -

   (Omit <session-id> to let ccpark auto-detect the current session.)
5. Confirm with the `#id` ccpark returns.
```

- [ ] **Step 4: Create `commands/waiting.md`**

```markdown
---
description: List Claude Code sessions parked in ccpark
---

Run `ccpark list` and show me the parked sessions I am waiting on. If I passed
arguments in `$ARGUMENTS`, treat them as a search and run `ccpark find $ARGUMENTS`
instead. Point out anything flagged OVERDUE or DUE, and remind me I can resume
one with `ccpark resume <id>`.
```

- [ ] **Step 5: Symlink the slash commands into place**

```bash
ln -sf ~/git/ccpark/commands/park.md ~/.claude/commands/park.md
ln -sf ~/git/ccpark/commands/waiting.md ~/.claude/commands/waiting.md
ls -l ~/.claude/commands/park.md ~/.claude/commands/waiting.md
```

- [ ] **Step 6: Append the integration block to the global CLAUDE.md**

Append this section to `~/git/dotfiles/.claude/CLAUDE.md` (the symlink target of `~/.claude/CLAUDE.md`):

```markdown
## Parking Claude Code sessions (ccpark)

`ccpark` (at `~/.bin/ccpark`, DB `~/.ccpark/ccpark.db`) tracks CC sessions I've
parked waiting on external actions. Use it whenever I ask to save/park a session
or to see what I'm waiting on.

- **"park / save this session"** → resolve THIS session's id (the dir name in
  your scratchpad path, i.e. the newest `*.jsonl` in the project dir; or let
  ccpark auto-detect by omitting the id). Draft a 3-6 bullet recap (done /
  blocked-on / next steps), show it to me, and on approval run:
  `printf '%s' "<recap>" | ccpark add <id> --note "<why parked>" --recap -`
- **"what am I waiting on / list parked sessions"** → `ccpark list`
  (flags OVERDUE/DUE first). Search with `ccpark find <query>`.
- **resume** → `ccpark resume <id>` (or `--print` to just show the command).
- Other verbs: `ccpark show <id>`, `ccpark edit <id> --note/--check-back/...`,
  `ccpark done <id>`, `ccpark rm <id>`.
```

- [ ] **Step 7: Verify integration files are in place**

```bash
test -L ~/.bin/ccpark && echo "cli symlink ok"
test -L ~/.claude/commands/park.md && echo "park cmd ok"
test -L ~/.claude/commands/waiting.md && echo "waiting cmd ok"
grep -q "ccpark" ~/git/dotfiles/.claude/CLAUDE.md && echo "claude.md block ok"
```

Expected: all four "ok" lines print.

- [ ] **Step 8: Commit**

```bash
cd ~/git/ccpark
git add commands/park.md commands/waiting.md
git commit -m "Add /park and /waiting slash commands"
cd ~/git/dotfiles
git add .claude/CLAUDE.md
git commit -m "Document ccpark session-parking workflow for Claude Code"
```

---

## Self-Review

**Spec coverage:**
- Both interfaces (CLI + conversational) → Tasks 5 (CLI) + 6 (CLAUDE.md/slash). ✓
- Flexible waiting model (note always, status default waiting, optional check_back) → schema Task 1, `add_session` Task 3. ✓
- Recap CC-drafts/user-tweaks, CLI stores → `--recap -` stdin path Task 5, `/park` Task 6. ✓
- Auto-extracted vs user fields → Task 2 extraction + Task 3 add. ✓
- Upsert preserving id, no clobber → Task 3 tests. ✓
- Current-session detection → Task 2 `detect_current_session` + Task 5 `cmd_add`. ✓
- list (waiting default, overdue/due first, --repo/--due/--all) → Task 4. ✓
- find across columns → Task 4. ✓
- show / resume (exec + --print) / done / rm / edit → Task 5. ✓
- Storage at `~/.ccpark/ccpark.db`, `CCPARK_DB` override → Task 1. ✓
- Slash commands + install symlinks → Task 6. ✓
- Edge cases (missing transcript, deleted cwd, malformed lines) → Tasks 2/3/5. ✓

**Placeholder scan:** No TBD/TODO; every code step has complete code; every command has expected output. ✓

**Type consistency:** `resolve_ref`/`add_session`/`edit_session`/`list_sessions`/`find_sessions`/`compute_flag`/`resume_command`/`format_row`/`_age`/`_rank_key`/`_ordered` names are used identically wherever referenced across Tasks 3–5. `--check-back` consistently maps to `dest="check_back"`. ✓
