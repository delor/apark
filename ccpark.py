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
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return conn


def now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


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
