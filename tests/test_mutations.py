import os
import shutil

import pytest
import ccpark

FIXT = os.path.join(os.path.dirname(__file__), "fixtures", "sample.jsonl")


@pytest.fixture
def conn(tmp_path):
    return ccpark.connect(str(tmp_path / "t.db"))


def _projects_with(tmp_path, session_id):
    """Copy the fixture into a fake projects dir as <session_id>.jsonl."""
    proj = tmp_path / "projects" / "-home-me-git-regional-api-gateway"
    proj.mkdir(parents=True)
    shutil.copy(FIXT, proj / f"{session_id}.jsonl")
    return str(tmp_path / "projects")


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


def test_add_reparks_done_session_back_to_waiting(conn):
    ccpark.add_session(conn, "s1", cwd="/tmp/proj", auto=False)
    ccpark.mark_done(conn, 1)
    row = ccpark.add_session(conn, "s1", note="back", auto=False)
    assert row["status"] == "waiting"
    assert row["note"] == "back"


def test_add_auto_true_refreshes_metadata(tmp_path):
    conn = ccpark.connect(str(tmp_path / "t.db"))
    pdir = _projects_with(tmp_path, "sess-1")
    row = ccpark.add_session(conn, "sess-1", projects_dir=pdir)
    assert row["title"] == "pool-sizing-investigation"
    assert row["cwd"] == "/home/me/git/regional-api-gateway"
    assert row["project"] == "regional-api-gateway"


def test_add_session_prefers_live_git_branch_over_head(tmp_path):
    import subprocess
    # the session's cwd is a real repo on branch "mainline"...
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "mainline", str(repo)], check=True)
    # ...but the transcript only ever recorded the detached-HEAD sentinel
    proj = tmp_path / "projects" / "-repo"
    proj.mkdir(parents=True)
    (proj / "sess.jsonl").write_text(
        '{"cwd":"%s","gitBranch":"HEAD"}\n' % repo)
    conn = ccpark.connect(str(tmp_path / "t.db"))
    row = ccpark.add_session(conn, "sess", projects_dir=str(tmp_path / "projects"))
    assert row["git_branch"] == "mainline"  # live branch wins, not "HEAD"
