import datetime
import pytest
import apark

TODAY = datetime.date(2026, 7, 16)


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("APARK_DB", str(path))
    # add-tests below run with auto=True (the default), which would otherwise
    # extract_metadata() against the *real* ~/.claude/projects. Point the
    # claude harness at an empty tmp dir so no test ever globs the real HOME.
    monkeypatch.setattr(apark.HARNESSES["claude"], "store_root", str(tmp_path / "claude-store"))
    return str(path)


def test_resume_command_quotes_cwd(db):
    conn = apark.connect(db)
    row = apark.add_session(conn, "sess-9", cwd="/home/me/my repo", auto=False)
    assert apark.resume_command(row) == "cd '/home/me/my repo' && claude -r sess-9"


def test_age():
    assert apark._age("2026-07-16T09:00:00", TODAY) == "today"
    assert apark._age("2026-07-13T09:00:00", TODAY) == "3d ago"


def test_main_add_then_list(db, capsys):
    assert apark.main(["add", "s1", "--cwd", "/tmp/proj", "--note", "waiting PR",
                       "--harness", "claude"]) == 0
    capsys.readouterr()
    assert apark.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "#1" in out and "waiting PR" in out


def test_main_add_reads_recap_from_stdin(db, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("line1\nline2\n"))
    apark.main(["add", "s1", "--cwd", "/tmp", "--recap", "-", "--harness", "claude"])
    conn = apark.connect(db)
    assert apark.resolve_ref(conn, "s1")["recap"] == "line1\nline2"


def test_main_resume_print(db, capsys):
    apark.main(["add", "s1", "--cwd", "/tmp/proj", "--harness", "claude"])
    capsys.readouterr()
    assert apark.main(["resume", "1", "--print"]) == 0
    assert "claude -r s1" in capsys.readouterr().out


def test_main_done_and_find(db, capsys):
    apark.main(["add", "s1", "--cwd", "/tmp", "--note", "pool sizing", "--harness", "claude"])
    apark.main(["done", "1"])
    capsys.readouterr()
    apark.main(["find", "pool"])
    assert "#1" in capsys.readouterr().out


def test_main_unknown_ref_errors(db, capsys):
    assert apark.main(["show", "999"]) == 1
    assert "not found" in capsys.readouterr().err.lower()


def test_main_resume_missing_cwd_falls_back(db, capsys):
    apark.main(["add", "s1", "--cwd", "/tmp/apark-nonexistent-xyz", "--harness", "claude"])
    capsys.readouterr()
    assert apark.main(["resume", "1"]) == 1
    assert "claude -r" in capsys.readouterr().err
