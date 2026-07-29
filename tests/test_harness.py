import pytest
import apark


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("APARK_DB", str(path))
    return str(path)


def test_claude_registered():
    h = apark.HARNESSES["claude"]
    assert h.short == "cc"


def test_claude_metadata_from_fixture(tmp_path, monkeypatch):
    proj = tmp_path / "-tmp-proj"
    proj.mkdir()
    fixture = open("tests/fixtures/sample.jsonl").read()
    (proj / "abc-123.jsonl").write_text(fixture)
    monkeypatch.setattr(apark.HARNESSES["claude"], "store_root", str(tmp_path))
    md = apark.HARNESSES["claude"].extract_metadata("abc-123")
    assert md["cwd"]  # same values test_extract.py asserts today


def test_resume_command_dispatches(db):
    conn = apark.connect(db)
    row = apark.add_session(conn, "s-c", cwd="/tmp/x", auto=False, harness="claude")
    assert apark.resume_command(row) == "cd /tmp/x && claude -r s-c"
