import os
import sqlite3
import apark


# V1 schema (before harness column was added)
V1_SCHEMA = """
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


def test_legacy_db_moved(tmp_path, monkeypatch, capsys):
    old = tmp_path / ".ccpark" / "ccpark.db"
    old.parent.mkdir()
    conn = sqlite3.connect(old)
    conn.execute("CREATE TABLE t(x)")
    conn.close()
    new = tmp_path / ".apark" / "apark.db"
    apark._migrate_legacy_db(str(new), legacy=str(old))
    assert new.exists() and not old.exists()
    assert "moved" in capsys.readouterr().err.lower()


def test_legacy_db_not_moved_when_new_exists(tmp_path):
    old = tmp_path / "old.db"
    old.write_bytes(b"")
    new = tmp_path / "new.db"
    new.write_bytes(b"x")
    apark._migrate_legacy_db(str(new), legacy=str(old))
    assert old.exists()


def test_connect_creates_db_and_schema(tmp_path):
    db = tmp_path / "t.db"
    conn = apark.connect(str(db))
    assert db.exists()
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(sessions)")}
    assert {"id", "session_id", "harness", "cwd", "project", "title", "last_prompt",
            "git_branch", "pr_number", "pr_url", "note", "recap", "status",
            "check_back", "tags", "created_at", "updated_at"} <= cols


def test_user_version_set(tmp_path):
    conn = apark.connect(str(tmp_path / "t.db"))
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2


def test_connect_is_idempotent(tmp_path):
    db = str(tmp_path / "t.db")
    apark.connect(db).execute(
        "INSERT INTO sessions (session_id, cwd, status, created_at, updated_at)"
        " VALUES ('s1','/tmp','waiting','2026-01-01T00:00:00','2026-01-01T00:00:00')")
    conn2 = apark.connect(db)  # reconnect must not wipe or error
    assert conn2.execute("SELECT count(*) FROM sessions").fetchone()[0] == 1


def test_db_path_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("APARK_DB", str(tmp_path / "custom.db"))
    assert apark.db_path() == str(tmp_path / "custom.db")


def test_v1_db_migrates_to_v2(tmp_path):
    path = str(tmp_path / "v1.db")
    conn = sqlite3.connect(path)
    conn.executescript(V1_SCHEMA)
    conn.execute("PRAGMA user_version = 1")
    conn.execute("INSERT INTO sessions (session_id, cwd, created_at, updated_at)"
                 " VALUES ('s1','/tmp','2026-07-29T10:00:00','2026-07-29T10:00:00')")
    conn.commit()
    conn.close()
    conn = apark.connect(path)
    row = conn.execute("SELECT harness FROM sessions WHERE session_id='s1'").fetchone()
    assert row["harness"] == "claude"
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2


def test_add_session_stores_harness(tmp_path):
    db = str(tmp_path / "t.db")
    conn = apark.connect(db)
    row = apark.add_session(conn, "sx", cwd="/tmp", auto=False, harness="codex")
    assert row["harness"] == "codex"
