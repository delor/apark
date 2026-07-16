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


def test_main_resume_missing_cwd_falls_back(db, capsys):
    ccpark.main(["add", "s1", "--cwd", "/tmp/ccpark-nonexistent-xyz"])
    capsys.readouterr()
    assert ccpark.main(["resume", "1"]) == 1
    assert "claude -r" in capsys.readouterr().err
