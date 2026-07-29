import sqlite3
import apark


def test_connect_creates_db_and_schema(tmp_path):
    db = tmp_path / "t.db"
    conn = apark.connect(str(db))
    assert db.exists()
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(sessions)")}
    assert {"id", "session_id", "cwd", "project", "title", "last_prompt",
            "git_branch", "pr_number", "pr_url", "note", "recap", "status",
            "check_back", "tags", "created_at", "updated_at"} <= cols


def test_user_version_set(tmp_path):
    conn = apark.connect(str(tmp_path / "t.db"))
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 1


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
