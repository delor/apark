import datetime
import os
import shutil
import sqlite3

import pytest
import apark

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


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
    fixture = open(os.path.join(FIXTURES, "sample.jsonl")).read()
    (proj / "abc-123.jsonl").write_text(fixture)
    monkeypatch.setattr(apark.HARNESSES["claude"], "store_root", str(tmp_path))
    md = apark.HARNESSES["claude"].extract_metadata("abc-123")
    assert md["cwd"]  # same values test_extract.py asserts today


def test_resume_command_dispatches(db):
    conn = apark.connect(db)
    row = apark.add_session(conn, "s-c", cwd="/tmp/x", auto=False, harness="claude")
    assert apark.resume_command(row) == "cd /tmp/x && claude -r s-c"


def test_claude_current_mtime_matches_newest_file(tmp_path, monkeypatch):
    proj = tmp_path / "-tmp-proj"
    proj.mkdir()
    old = proj / "old.jsonl"
    new = proj / "new.jsonl"
    old.write_text("{}\n")
    new.write_text("{}\n")
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))
    monkeypatch.setattr(apark.HARNESSES["claude"], "store_root", str(tmp_path))
    assert apark.HARNESSES["claude"].current_mtime() == 2000


def test_claude_current_mtime_none_when_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(apark.HARNESSES["claude"], "store_root", str(tmp_path))
    assert apark.HARNESSES["claude"].current_mtime() is None


# ---------------------------------------------------------------- codex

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


# ---------------------------------------------------------------- pi

PI_NO_TITLE_ID = "019faf3b-eebb-7c91-a2eb-b11b18188541"
PI_TITLED_ID = "019faf3d-0a88-75be-beb8-9908cef3bd1a"


@pytest.fixture
def pi_store(tmp_path, monkeypatch):
    shutil.copytree(os.path.join(FIXTURES, "pi"), tmp_path / "sessions")
    proj = tmp_path / "sessions" / "--tmp-pi-capture--"
    os.utime(proj / f"2026-07-29T18-56-08-379Z_{PI_NO_TITLE_ID}.jsonl", (1000, 1000))
    os.utime(proj / f"2026-07-29T18-57-21-032Z_{PI_TITLED_ID}.jsonl", (2000, 2000))
    monkeypatch.setattr(apark.HARNESSES["pi"], "store_root", str(tmp_path / "sessions"))


def test_pi_find_session(pi_store):
    h = apark.HARNESSES["pi"]
    assert h.find_session(PI_NO_TITLE_ID)
    assert not h.find_session("nope")


def test_pi_metadata_without_title(pi_store):
    md = apark.HARNESSES["pi"].extract_metadata(PI_NO_TITLE_ID)
    assert md == {"session_id": PI_NO_TITLE_ID, "cwd": "/tmp/pi-capture",
                  "project": "pi-capture", "last_prompt": "Reply with exactly: OK"}


def test_pi_metadata_with_title(pi_store):
    md = apark.HARNESSES["pi"].extract_metadata(PI_TITLED_ID)
    assert md == {"session_id": PI_TITLED_ID, "cwd": "/tmp/pi-capture",
                  "project": "pi-capture", "title": "capture test title",
                  "last_prompt": "Reply with exactly: OK"}


def test_pi_detect_current_picks_newest_mtime(pi_store):
    h = apark.HARNESSES["pi"]
    assert h.detect_current() == PI_TITLED_ID
    assert h.current_mtime() == 2000


def test_pi_current_mtime_none_when_store_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(apark.HARNESSES["pi"], "store_root", str(tmp_path / "nonexistent"))
    assert apark.HARNESSES["pi"].current_mtime() is None
    assert apark.HARNESSES["pi"].detect_current() is None


def test_pi_resume_argv(pi_store, db):
    conn = apark.connect(db)
    row = apark.add_session(conn, PI_NO_TITLE_ID, cwd="/tmp/pi-capture", auto=False, harness="pi")
    assert apark.HARNESSES["pi"].resume_argv(row) == ["pi", "--session", PI_NO_TITLE_ID]


# ---------------------------------------------------------------- opencode

OPENCODE_SESSION_DDL = """CREATE TABLE session (
  id TEXT, directory TEXT, title TEXT, time_updated INTEGER, time_archived INTEGER)"""
OPENCODE_MESSAGE_DDL = """CREATE TABLE message (
  id TEXT, session_id TEXT, time_created INTEGER, data TEXT)"""
OPENCODE_PART_DDL = """CREATE TABLE part (
  id TEXT, message_id TEXT, session_id TEXT, time_created INTEGER, data TEXT)"""


@pytest.fixture
def opencode_store(tmp_path, monkeypatch):
    conn = sqlite3.connect(tmp_path / "opencode.db")
    conn.execute(OPENCODE_SESSION_DDL)
    conn.execute(OPENCODE_MESSAGE_DDL)
    conn.execute(OPENCODE_PART_DDL)
    conn.execute("INSERT INTO session VALUES ('ses-1','/tmp/proj','Fix bug',1000,NULL)")
    conn.execute("INSERT INTO session VALUES ('ses-2','/tmp/proj2','Untitled',2000,NULL)")
    conn.execute("INSERT INTO session VALUES ('ses-3','/tmp/x','Archived',3000,3500)")
    conn.execute("INSERT INTO session VALUES ('ses-4','/tmp/y','Multi',50,NULL)")
    conn.execute("INSERT INTO message VALUES ('msg-1','ses-1',100,'{\"role\":\"user\"}')")
    conn.execute("INSERT INTO part VALUES ('prt-1','msg-1','ses-1',100,"
                "'{\"type\":\"text\",\"text\":\"please fix the bug\"}')")
    conn.execute("INSERT INTO message VALUES ('msg-2','ses-1',200,'{\"role\":\"assistant\"}')")
    conn.execute("INSERT INTO part VALUES ('prt-2','msg-2','ses-1',200,"
                "'{\"type\":\"text\",\"text\":\"done\"}')")
    conn.execute("INSERT INTO message VALUES ('msg-4a','ses-4',100,'{\"role\":\"user\"}')")
    conn.execute("INSERT INTO part VALUES ('prt-4a','msg-4a','ses-4',100,"
                "'{\"type\":\"text\",\"text\":\"first prompt\"}')")
    conn.execute("INSERT INTO message VALUES ('msg-4b','ses-4',200,'{\"role\":\"assistant\"}')")
    conn.execute("INSERT INTO part VALUES ('prt-4b','msg-4b','ses-4',200,"
                "'{\"type\":\"step-start\"}')")
    conn.execute("INSERT INTO message VALUES ('msg-4c','ses-4',300,'{\"role\":\"user\"}')")
    conn.execute("INSERT INTO part VALUES ('prt-4c','msg-4c','ses-4',300,"
                "'{\"type\":\"text\",\"text\":\"second prompt\"}')")
    conn.commit(); conn.close()
    monkeypatch.setattr(apark.HARNESSES["opencode"], "store_root", str(tmp_path))


def test_opencode_find_and_metadata(opencode_store):
    h = apark.HARNESSES["opencode"]
    assert h.find_session("ses-1") and not h.find_session("zz")
    md = h.extract_metadata("ses-1")
    assert md == {"cwd": "/tmp/proj", "project": "proj", "title": "Fix bug",
                  "last_prompt": "please fix the bug"}


def test_opencode_metadata_skips_last_prompt_when_no_messages(opencode_store):
    # ses-2 has a title but no message/part rows at all -- the join yields
    # nothing, so last_prompt is simply absent rather than raising.
    md = apark.HARNESSES["opencode"].extract_metadata("ses-2")
    assert md == {"cwd": "/tmp/proj2", "project": "proj2", "title": "Untitled"}


def test_opencode_last_prompt_picks_latest_user_text_part(opencode_store):
    # ses-4 has two user text prompts plus a non-text assistant part in
    # between; the latest user text part must win, and the non-text part
    # must be skipped rather than breaking the scan.
    md = apark.HARNESSES["opencode"].extract_metadata("ses-4")
    assert md["last_prompt"] == "second prompt"


def test_opencode_detect_skips_archived(opencode_store):
    assert apark.HARNESSES["opencode"].detect_current() == "ses-2"  # ses-3 newest but archived


def test_opencode_resume_argv(opencode_store, db):
    conn = apark.connect(db)
    row = apark.add_session(conn, "ses-1", cwd="/tmp/proj", auto=False, harness="opencode")
    assert apark.HARNESSES["opencode"].resume_argv(row) == ["opencode", "-s", "ses-1"]


def test_opencode_current_mtime_without_wal_uses_db_mtime(opencode_store, tmp_path):
    os.utime(tmp_path / "opencode.db", (1234, 1234))
    assert apark.HARNESSES["opencode"].current_mtime() == 1234


def test_opencode_current_mtime_considers_wal_file(opencode_store, tmp_path):
    os.utime(tmp_path / "opencode.db", (1000, 1000))
    wal = tmp_path / "opencode.db-wal"
    wal.write_text("")
    os.utime(wal, (5000, 5000))
    assert apark.HARNESSES["opencode"].current_mtime() == 5000


def test_opencode_current_mtime_none_when_store_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(apark.HARNESSES["opencode"], "store_root", str(tmp_path / "nonexistent"))
    assert apark.HARNESSES["opencode"].current_mtime() is None
    assert apark.HARNESSES["opencode"].detect_current() is None


# ---------------------------------------------------------------- fakes


class FakeHarness(apark.Harness):
    def __init__(self, name, short, ids, newest=None, mtime=None):
        super().__init__(name=name, short=short, store_root="/nonexistent")
        self.ids, self.newest, self.mtime = set(ids), newest, mtime

    def find_session(self, sid):
        return sid in self.ids

    def detect_current(self):
        return self.newest

    def extract_metadata(self, sid):
        return {"cwd": f"/fake/{self.name}"}

    def resume_argv(self, row):
        return [self.name, row["session_id"]]

    def current_mtime(self):
        return self.mtime


@pytest.fixture
def fakes(monkeypatch):
    reg = {"alpha": FakeHarness("alpha", "aa", {"s-a"}, newest="s-a"),
           "beta": FakeHarness("beta", "bb", {"s-b"})}
    monkeypatch.setattr(apark, "HARNESSES", reg)
    return reg


# ---------------------------------------------------------------- infer_harness

def test_infer_unique(fakes):
    assert apark.infer_harness("s-a") == "alpha"


def test_infer_none_lists_stores(fakes):
    with pytest.raises(ValueError) as e:
        apark.infer_harness("nope")
    msg = str(e.value)
    assert "alpha" in msg and "beta" in msg
    assert "/nonexistent" in msg
    assert "--harness" in msg


def test_infer_multiple_lists_matches(monkeypatch):
    reg = {"alpha": FakeHarness("alpha", "aa", {"dup"}),
           "beta": FakeHarness("beta", "bb", {"dup"})}
    monkeypatch.setattr(apark, "HARNESSES", reg)
    with pytest.raises(ValueError) as e:
        apark.infer_harness("dup")
    msg = str(e.value)
    assert "alpha" in msg and "beta" in msg
    assert "--harness" in msg


# ---------------------------------------------------------------- detect_current_any

def test_detect_current_any_picks_newest_mtime(monkeypatch):
    reg = {"alpha": FakeHarness("alpha", "aa", set(), newest="s-a", mtime=100),
           "beta": FakeHarness("beta", "bb", set(), newest="s-b", mtime=200)}
    monkeypatch.setattr(apark, "HARNESSES", reg)
    assert apark.detect_current_any() == ("beta", "s-b")


def test_detect_current_any_ignores_harness_with_no_current(fakes):
    # beta has no current session (newest=None); alpha does.
    assert apark.detect_current_any() == ("alpha", "s-a")


def test_detect_current_any_none_when_nothing_current(monkeypatch):
    reg = {"alpha": FakeHarness("alpha", "aa", set()),
           "beta": FakeHarness("beta", "bb", set())}
    monkeypatch.setattr(apark, "HARNESSES", reg)
    assert apark.detect_current_any() == (None, None)


# ---------------------------------------------------------------- cmd_add

def test_cmd_add_forced_harness_skips_inference(db, fakes):
    # "s-a" only matches alpha's store, but --harness beta forces beta anyway.
    assert apark.main(["add", "s-a", "--harness", "beta"]) == 0
    conn = apark.connect(db)
    row = apark.resolve_ref(conn, "s-a")
    assert row["harness"] == "beta"
    assert row["cwd"] == "/fake/beta"


def test_cmd_add_infers_unique_harness(db, fakes):
    assert apark.main(["add", "s-a"]) == 0
    conn = apark.connect(db)
    row = apark.resolve_ref(conn, "s-a")
    assert row["harness"] == "alpha"
    assert row["cwd"] == "/fake/alpha"


def test_cmd_add_errors_when_harness_cannot_be_inferred(db, fakes, capsys):
    assert apark.main(["add", "nope"]) == 1
    err = capsys.readouterr().err
    assert "alpha" in err and "beta" in err and "--harness" in err
    conn = apark.connect(db)
    assert apark.resolve_ref(conn, "nope") is None


def test_cmd_add_bare_with_harness_uses_that_adapters_detect_current(db, fakes):
    assert apark.main(["add", "--harness", "alpha"]) == 0
    conn = apark.connect(db)
    row = apark.resolve_ref(conn, "s-a")
    assert row is not None
    assert row["harness"] == "alpha"
    assert row["cwd"] == "/fake/alpha"


def test_cmd_add_bare_without_harness_picks_newest_across_adapters(db, monkeypatch):
    reg = {"alpha": FakeHarness("alpha", "aa", set(), newest="s-a", mtime=100),
           "beta": FakeHarness("beta", "bb", set(), newest="s-b", mtime=200)}
    monkeypatch.setattr(apark, "HARNESSES", reg)
    assert apark.main(["add"]) == 0
    conn = apark.connect(db)
    row = apark.resolve_ref(conn, "s-b")
    assert row is not None
    assert row["harness"] == "beta"


# ---------------------------------------------------------------- list/find --harness

def test_list_sessions_harness_filter(db, fakes):
    conn = apark.connect(db)
    apark.add_session(conn, "s-a", cwd="/tmp/a", auto=False, harness="alpha")
    apark.add_session(conn, "s-b", cwd="/tmp/b", auto=False, harness="beta")
    rows = apark.list_sessions(conn, all=True, harness="alpha")
    assert [r["session_id"] for r in rows] == ["s-a"]


def test_find_sessions_harness_filter(db, fakes):
    conn = apark.connect(db)
    apark.add_session(conn, "s-a", cwd="/tmp/a", note="pool sizing", auto=False, harness="alpha")
    apark.add_session(conn, "s-b", cwd="/tmp/b", note="pool sizing", auto=False, harness="beta")
    rows = apark.find_sessions(conn, "pool", harness="beta")
    assert [r["session_id"] for r in rows] == ["s-b"]


def test_main_list_harness_filter(db, fakes, capsys):
    apark.main(["add", "s-a", "--cwd", "/tmp/a", "--harness", "alpha"])
    apark.main(["add", "s-b", "--cwd", "/tmp/b", "--harness", "beta"])
    capsys.readouterr()
    apark.main(["list", "--all", "--harness", "beta"])
    out = capsys.readouterr().out
    assert "bb" in out
    assert "aa" not in out


# ---------------------------------------------------------------- format_row

def test_format_row_prefixes_project_with_short_code(db):
    conn = apark.connect(db)
    apark.add_session(conn, "s1", cwd="/tmp", auto=False, harness="claude")
    conn.execute("UPDATE sessions SET project='kushki-payment-gateway' WHERE session_id='s1'")
    conn.commit()
    row = apark.resolve_ref(conn, "s1")
    line = apark.format_row(row, datetime.date(2026, 7, 29))
    assert "cc kushki-payment" in line


def test_format_row_uses_fake_short_code(db, fakes):
    conn = apark.connect(db)
    row = apark.add_session(conn, "s-a", cwd="/tmp/a", auto=False, harness="alpha")
    line = apark.format_row(row, datetime.date(2026, 7, 29))
    assert "aa" in line


# ---------------------------------------------------------------- cmd_resume

def test_cmd_resume_filenotfound_names_argv0(db, fakes, monkeypatch, capsys, tmp_path):
    conn = apark.connect(db)
    cwd = tmp_path / "proj"
    cwd.mkdir()
    apark.add_session(conn, "s-b", cwd=str(cwd), auto=False, harness="beta")

    def fake_execvp(cmd, argv):
        raise FileNotFoundError

    monkeypatch.setattr(apark.os, "execvp", fake_execvp)
    row = apark.resolve_ref(conn, "s-b")
    assert apark.main(["resume", str(row["id"])]) == 1
    err = capsys.readouterr().err
    assert "beta not found" in err
