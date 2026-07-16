import pytest
import ccpark


@pytest.fixture
def conn(tmp_path):
    return ccpark.connect(str(tmp_path / "t.db"))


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
