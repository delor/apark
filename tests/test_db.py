import os
import sqlite3
import apark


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
