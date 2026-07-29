#!/usr/bin/env python3
"""apark — park agent sessions (claude/codex/pi/opencode) and resume them later."""
import argparse
import datetime
import glob
import json
import os
import shlex
import sqlite3
import subprocess
import sys

DB_ENV = "APARK_DB"
DEFAULT_DB = "~/.apark/apark.db"
LEGACY_DB = "~/.ccpark/ccpark.db"
SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT    NOT NULL UNIQUE,
    harness      TEXT    NOT NULL DEFAULT 'claude',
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


def _migrate_legacy_db(new_path, legacy=None):
    legacy = os.path.expanduser(legacy or LEGACY_DB)
    if os.path.exists(new_path) or not os.path.exists(legacy):
        return
    os.makedirs(os.path.dirname(os.path.abspath(new_path)), exist_ok=True)
    os.replace(legacy, new_path)
    print(f"apark: moved legacy DB {legacy} -> {new_path}", file=sys.stderr)


def connect(path=None):
    explicit_path = path is not None
    path = path or db_path()
    # Only migrate legacy DB when using default path (not when APARK_DB is set or explicit path given)
    if not explicit_path and not os.environ.get(DB_ENV):
        _migrate_legacy_db(path)
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)

    # Migration logic: upgrade from v1 to v2 if needed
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

    return conn


def now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


class Harness:
    """Base adapter for an agent harness whose sessions apark can park/resume.

    `store_root` is a plain instance attribute (not a property) so tests can
    monkeypatch it directly, e.g. `monkeypatch.setattr(harness, "store_root", ...)`.
    """

    def __init__(self, name, short, store_root):
        self.name = name
        self.short = short
        self.store_root = store_root

    def find_session(self, session_id):
        raise NotImplementedError

    def detect_current(self):
        raise NotImplementedError

    def extract_metadata(self, session_id):
        raise NotImplementedError

    def resume_argv(self, row):
        raise NotImplementedError

    def current_mtime(self):
        """Newest mtime (float epoch seconds) in this harness's store, or
        None if unknown/empty. Used by detect_current_any() to rank the most
        recently active session across all registered harnesses. Optional:
        the default returns None, which detect_current_any() treats as the
        least-recent (only chosen if no other harness has a candidate)."""
        return None


class ClaudeHarness(Harness):
    def _transcript_path(self, session_id, store_root=None):
        root = os.path.expanduser(store_root if store_root is not None else self.store_root)
        matches = glob.glob(os.path.join(root, "*", f"{session_id}.jsonl"))
        return matches[0] if matches else None

    def _latest_file(self, store_root=None):
        root = os.path.expanduser(store_root if store_root is not None else self.store_root)
        files = glob.glob(os.path.join(root, "*", "*.jsonl"))
        return max(files, key=os.path.getmtime) if files else None

    def find_session(self, session_id, store_root=None):
        return self._transcript_path(session_id, store_root) is not None

    def extract_metadata(self, session_id, store_root=None):
        md = {"session_id": session_id}
        path = self._transcript_path(session_id, store_root)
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
                if d.get("gitBranch") and d["gitBranch"] != "HEAD":
                    git_branch = d["gitBranch"]  # "HEAD" is the detached sentinel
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

    def detect_current(self, store_root=None):
        latest = self._latest_file(store_root)
        return os.path.splitext(os.path.basename(latest))[0] if latest else None

    def current_mtime(self, store_root=None):
        latest = self._latest_file(store_root)
        return os.path.getmtime(latest) if latest else None

    def resume_argv(self, row):
        return ["claude", "-r", row["session_id"]]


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

    def current_mtime(self):
        path = self._db()
        return os.path.getmtime(path) if path else None


class PiHarness(Harness):
    """pi (github.com/earendil-works/pi-coding-agent) sessions.

    Sessions live under `<store_root>/<mangled-cwd>/<timestamp>_<id>.jsonl`,
    one JSON object per line. Unlike Claude, the basename is NOT the session
    id (it's prefixed by a timestamp) — see tests/fixtures/pi/README.md for
    the mangling rule and full JSONL shape this was captured from. pi never
    persists git branch or PR info, so those keys are simply never set here;
    apark's live current_git_branch() fallback covers the former.
    """

    def _session_path(self, session_id, store_root=None):
        root = os.path.expanduser(store_root if store_root is not None else self.store_root)
        matches = glob.glob(os.path.join(root, "*", f"*_{session_id}.jsonl"))
        return matches[0] if matches else None

    def _latest_file(self, store_root=None):
        root = os.path.expanduser(store_root if store_root is not None else self.store_root)
        files = glob.glob(os.path.join(root, "*", "*.jsonl"))
        return max(files, key=os.path.getmtime) if files else None

    def find_session(self, session_id, store_root=None):
        return self._session_path(session_id, store_root) is not None

    def extract_metadata(self, session_id, store_root=None):
        md = {"session_id": session_id}
        path = self._session_path(session_id, store_root)
        if not path:
            return md
        cwd = title = last_prompt = None
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except json.JSONDecodeError:
                    continue
                t = d.get("type")
                if t == "session" and d.get("cwd"):
                    cwd = d["cwd"]
                elif t == "session_info":
                    # Only the most recent session_info line counts; an empty
                    # name explicitly clears the title (mirrors pi's own
                    # getSessionName()), so this overwrites unconditionally.
                    name = d.get("name")
                    title = name.strip() if name and name.strip() else None
                elif t == "message":
                    msg = d.get("message") or {}
                    if msg.get("role") == "user":
                        parts = [c.get("text", "") for c in msg.get("content", [])
                                 if isinstance(c, dict) and c.get("type") == "text"]
                        text = "\n".join(p for p in parts if p).strip()
                        if text:
                            last_prompt = text
        if cwd:
            md["cwd"] = cwd
            md["project"] = os.path.basename(cwd.rstrip("/"))
        if title:
            md["title"] = title
        if last_prompt:
            md["last_prompt"] = last_prompt
        return md

    def detect_current(self, store_root=None):
        latest = self._latest_file(store_root)
        if not latest:
            return None
        stem = os.path.splitext(os.path.basename(latest))[0]
        return stem.split("_", 1)[1] if "_" in stem else stem

    def current_mtime(self, store_root=None):
        latest = self._latest_file(store_root)
        return os.path.getmtime(latest) if latest else None

    def resume_argv(self, row):
        return ["pi", "--session", row["session_id"]]


class OpencodeHarness(Harness):
    """opencode (github.com/sst/opencode) sessions.

    Read-only SQLite store, same shape as CodexHarness but a fixed filename
    (`<store_root>/opencode.db`, no version glob) — see
    tests/fixtures/opencode/README.md for the full captured schema.

    `session.directory`/`session.title` are direct columns (no join needed
    for cwd/title). There is no flat "last prompt" column though: the text
    lives on the `part` table, one-to-many under `message` (which itself only
    carries a `role`, not the text) — extract_metadata joins the two and
    parses each row's JSON `data` blob in Python rather than relying on
    SQLite's json1 extension, so this degrades the same silent way as a
    missing table/file if the JSON is ever malformed. No git_branch column
    exists on session either; apark's live current_git_branch() fallback
    covers it, same as for pi.
    """

    def _db(self):
        path = os.path.join(os.path.expanduser(self.store_root), "opencode.db")
        return path if os.path.exists(path) else None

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
        return bool(self._query("SELECT 1 FROM session WHERE id=?", (sid,)))

    def detect_current(self):
        rows = self._query("SELECT id FROM session WHERE time_archived IS NULL "
                           "ORDER BY time_updated DESC LIMIT 1")
        return rows[0]["id"] if rows else None

    def _last_user_prompt(self, sid):
        rows = self._query(
            "SELECT m.data AS msg_data, p.data AS part_data FROM message m "
            "JOIN part p ON p.message_id = m.id WHERE m.session_id=? "
            "ORDER BY m.time_created DESC, p.time_created DESC", (sid,))
        for row in rows:
            try:
                msg = json.loads(row["msg_data"])
                part = json.loads(row["part_data"])
            except (json.JSONDecodeError, TypeError):
                continue
            if msg.get("role") == "user" and part.get("type") == "text":
                text = part.get("text")
                if text: return text
        return None

    def extract_metadata(self, sid):
        rows = self._query("SELECT * FROM session WHERE id=?", (sid,))
        if not rows: return {}
        r = rows[0]; md = {}
        if r["directory"]:
            md["cwd"] = r["directory"]; md["project"] = os.path.basename(r["directory"].rstrip("/"))
        if r["title"]: md["title"] = r["title"]
        prompt = self._last_user_prompt(sid)
        if prompt: md["last_prompt"] = prompt
        return md

    def resume_argv(self, row):
        return ["opencode", "-s", row["session_id"]]

    def current_mtime(self):
        path = self._db()
        if not path: return None
        # WAL mode: opencode.db's own mtime can lag behind the last write if
        # that write is still only in the -wal sidecar (no checkpoint yet),
        # so fold in the -wal file's mtime too when it exists.
        mtime = os.path.getmtime(path)
        wal = path + "-wal"
        if os.path.exists(wal):
            mtime = max(mtime, os.path.getmtime(wal))
        return mtime


HARNESSES = {
    "claude": ClaudeHarness(name="claude", short="cc", store_root="~/.claude/projects"),
    "codex": CodexHarness(name="codex", short="cx", store_root="~/.codex"),
    "pi": PiHarness(name="pi", short="pi", store_root="~/.pi/agent/sessions"),
    "opencode": OpencodeHarness(name="opencode", short="oc", store_root="~/.local/share/opencode"),
}


def find_transcript(session_id, projects_dir=None):
    return HARNESSES["claude"]._transcript_path(session_id, projects_dir)


def extract_metadata(session_id, projects_dir=None):
    return HARNESSES["claude"].extract_metadata(session_id, projects_dir)


def detect_current_session(projects_dir=None):
    return HARNESSES["claude"].detect_current(projects_dir)


def _matching_harnesses(session_id):
    return [name for name, h in HARNESSES.items() if h.find_session(session_id)]


def infer_harness(session_id):
    """Return the single registered harness whose store contains session_id.

    Raises ValueError listing every searched store when nothing matches, or
    listing the matching harness names when more than one does; either way
    the message points the caller at --harness to disambiguate.
    """
    matches = _matching_harnesses(session_id)
    if len(matches) == 1:
        return matches[0]
    if not matches:
        stores = ", ".join(f"{name} ({h.store_root})" for name, h in HARNESSES.items())
        raise ValueError(
            f"session {session_id!r} not found in any harness store "
            f"(searched: {stores}); use --harness")
    raise ValueError(
        f"session {session_id!r} matches multiple harnesses "
        f"({', '.join(matches)}); use --harness")


def detect_current_any():
    """Return (harness_name, session_id) for the most recently active current
    session across all registered harnesses, or (None, None) if none has one.

    Ranked by each harness's current_mtime(); a harness that doesn't report a
    mtime (returns None) is treated as least-recent, so it's only chosen when
    no other harness has a candidate. Ties keep the earlier-registered
    harness.
    """
    best_name = best_sid = None
    best_rank = float("-inf")
    for name, h in HARNESSES.items():
        sid = h.detect_current()
        if sid is None:
            continue
        mtime = h.current_mtime()
        rank = mtime if mtime is not None else float("-inf")
        if best_sid is None or rank > best_rank:
            best_name, best_sid, best_rank = name, sid, rank
    return best_name, best_sid


def current_git_branch(cwd):
    """Return the checked-out branch of the repo at cwd, or None.

    Uses `git branch --show-current`, which prints an empty string on a
    detached HEAD, so a detached checkout yields None rather than the useless
    literal "HEAD" that transcripts record.
    """
    try:
        out = subprocess.run(["git", "-C", cwd, "branch", "--show-current"],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip() or None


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
                status=None, check_back=None, tags=None, harness=None,
                projects_dir=None, auto=True):
    if check_back is not None:
        _validate_date(check_back)
    extract_harness = harness or "claude"
    if auto:
        h = HARNESSES[extract_harness]
        if projects_dir is not None and extract_harness == "claude":
            md = h.extract_metadata(session_id, projects_dir)
        else:
            md = h.extract_metadata(session_id)
    else:
        md = {}
    resolved_cwd = cwd or md.get("cwd")
    if auto and resolved_cwd:
        # The transcript's gitBranch is often the "HEAD" sentinel; the repo's
        # live branch is the accurate, resume-relevant value.
        live_branch = current_git_branch(resolved_cwd)
        if live_branch:
            md["git_branch"] = live_branch
    tags_val = ",".join(tags) if tags else None
    now = now_iso()
    existing = conn.execute("SELECT * FROM sessions WHERE session_id=?",
                            (session_id,)).fetchone()
    if existing is None:
        if not resolved_cwd:
            raise ValueError("cwd is required (no transcript found); pass cwd")
        conn.execute(
            """INSERT INTO sessions
               (session_id, harness, cwd, project, title, last_prompt, git_branch,
                pr_number, pr_url, note, recap, status, check_back, tags,
                created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (session_id, extract_harness, resolved_cwd, md.get("project"), md.get("title"),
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
        effective_status = status
        if status is None and existing["status"] == "done":
            effective_status = "waiting"
        set_if("status", effective_status)
        set_if("check_back", check_back)
        set_if("tags", tags_val)
        set_if("harness", harness)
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


def list_sessions(conn, *, status="waiting", all=False, repo=None, due=False,
                  harness=None, today=None):
    today = today or datetime.date.today()
    clauses, params = [], []
    if not all:
        clauses.append("status=?")
        params.append(status)
    if repo:
        clauses.append("LOWER(project) LIKE ?")
        params.append(f"%{repo.lower()}%")
    if harness:
        clauses.append("harness=?")
        params.append(harness)
    q = "SELECT * FROM sessions"
    if clauses:
        q += " WHERE " + " AND ".join(clauses)
    rows = conn.execute(q, params).fetchall()
    if due:
        rows = [r for r in rows if compute_flag(r["check_back"], today) in ("OVERDUE", "DUE")]
    return _ordered(rows, today)


def find_sessions(conn, query, *, harness=None):
    cols = ["title", "note", "recap", "last_prompt", "project", "tags"]
    where = " OR ".join(f"LOWER(COALESCE({c},'')) LIKE ?" for c in cols)
    like = f"%{query.lower()}%"
    q = f"SELECT * FROM sessions WHERE ({where})"
    params = [like] * len(cols)
    if harness:
        q += " AND harness=?"
        params.append(harness)
    rows = conn.execute(q, params).fetchall()
    return _ordered(rows, datetime.date.today())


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
    h = HARNESSES.get(row["harness"])
    short = h.short if h else (row["harness"] or "")
    cell = f"{short} {row['project'] or ''}".strip()[:20]
    return f"{flag:<7} #{row['id']:<4} {cell:<20} {note:<40} {row['status']:<8} {when}"


def resume_command(row):
    argv = HARNESSES[row["harness"]].resume_argv(row)
    return f"cd {shlex.quote(row['cwd'])} && " + shlex.join(argv)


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
    forced = args.harness
    if args.session_id is None:
        if forced:
            harness_name = forced
            session_id = HARNESSES[forced].detect_current()
        else:
            harness_name, session_id = detect_current_any()
        if not session_id:
            print("No session id given and no current session found.", file=sys.stderr)
            return 1
        md = HARNESSES[harness_name].extract_metadata(session_id)
        print(f'Using most recent session: "{md.get("title", session_id)}"'
              f' ({session_id}) in {md.get("cwd", "?")} [{harness_name}]')
    else:
        session_id = args.session_id
        if forced:
            harness_name = forced
        else:
            try:
                harness_name = infer_harness(session_id)
            except ValueError as e:
                print(f"error: {e}", file=sys.stderr)
                return 1
    recap = _read_recap(args.recap) if args.recap is not None else None
    try:
        row = add_session(conn, session_id, cwd=args.cwd, note=args.note,
                          recap=recap, status=args.status,
                          check_back=args.check_back, tags=args.tag,
                          harness=harness_name)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"Parked #{row['id']} {row['project'] or row['session_id']}"
          f" ({row['status']}).")
    return 0


def cmd_list(args, conn):
    today = datetime.date.today()
    rows = list_sessions(conn, status=args.status, all=args.all,
                         repo=args.repo, due=args.due, harness=args.harness,
                         today=today)
    _print_rows(rows, today)
    return 0


def cmd_find(args, conn):
    _print_rows(find_sessions(conn, args.query, harness=args.harness), datetime.date.today())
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
    argv = HARNESSES[row["harness"]].resume_argv(row)
    try:
        os.execvp(argv[0], argv)
    except FileNotFoundError:
        print(f"{argv[0]} not found; run manually:\n{cmd}", file=sys.stderr)
        return 1


def cmd_done(args, conn):
    row = resolve_ref(conn, args.ref)
    if row is None:
        print(f"error: session {args.ref} not found", file=sys.stderr)
        return 1
    mark_done(conn, args.ref)
    print(f"Marked #{row['id']} done.")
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
    if not kwargs:
        print("error: nothing to update (pass --note/--status/--check-back/--tag/--recap)",
              file=sys.stderr)
        return 1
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
    p = argparse.ArgumentParser(prog="apark",
                                description="Park agent sessions and resume them later.")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="park (or re-park) a session")
    a.add_argument("session_id", nargs="?")
    a.add_argument("--cwd")
    a.add_argument("--note")
    a.add_argument("--status", choices=["waiting", "active", "done"])
    a.add_argument("--check-back", dest="check_back", metavar="YYYY-MM-DD")
    a.add_argument("--recap", help="text, or '-' to read stdin")
    a.add_argument("--tag", action="append")
    a.add_argument("--harness", choices=list(HARNESSES.keys()))
    a.set_defaults(func=cmd_add)

    ls = sub.add_parser("list", help="list parked sessions")
    ls.add_argument("--all", action="store_true")
    ls.add_argument("--status", default="waiting", choices=["waiting", "active", "done"])
    ls.add_argument("--repo")
    ls.add_argument("--due", action="store_true")
    ls.add_argument("--harness", choices=list(HARNESSES.keys()))
    ls.set_defaults(func=cmd_list)

    f = sub.add_parser("find", help="search parked sessions")
    f.add_argument("query")
    f.add_argument("--harness", choices=list(HARNESSES.keys()))
    f.set_defaults(func=cmd_find)

    sh = sub.add_parser("show", help="show one session in full")
    sh.add_argument("ref")
    sh.set_defaults(func=cmd_show)

    r = sub.add_parser("resume", help="resume a session (cd + the harness's resume command)")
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
