import datetime
import pytest
import ccpark

TODAY = datetime.date(2026, 7, 16)


@pytest.fixture
def conn(tmp_path):
    return ccpark.connect(str(tmp_path / "t.db"))


def test_compute_flag():
    assert ccpark.compute_flag("2026-07-10", TODAY) == "OVERDUE"
    assert ccpark.compute_flag("2026-07-16", TODAY) == "DUE"
    assert ccpark.compute_flag("2026-07-20", TODAY) == ""
    assert ccpark.compute_flag(None, TODAY) == ""


def test_list_defaults_to_waiting_only(conn):
    ccpark.add_session(conn, "s1", cwd="/tmp/a", auto=False)
    ccpark.add_session(conn, "s2", cwd="/tmp/b", status="done", auto=False)
    rows = ccpark.list_sessions(conn, today=TODAY)
    assert [r["session_id"] for r in rows] == ["s1"]


def test_list_ordering_overdue_then_due_then_future_then_undated(conn):
    ccpark.add_session(conn, "undated", cwd="/tmp/u", auto=False)
    ccpark.add_session(conn, "future", cwd="/tmp/f", check_back="2026-07-20", auto=False)
    ccpark.add_session(conn, "due", cwd="/tmp/d", check_back="2026-07-16", auto=False)
    ccpark.add_session(conn, "overdue", cwd="/tmp/o", check_back="2026-07-10", auto=False)
    order = [r["session_id"] for r in ccpark.list_sessions(conn, today=TODAY)]
    assert order == ["overdue", "due", "future", "undated"]


def test_list_repo_and_due_and_all_filters(conn):
    ccpark.add_session(conn, "s1", cwd="/home/me/regional-api-gateway", auto=False)
    ccpark.add_session(conn, "s2", cwd="/home/me/dms", check_back="2026-07-10", auto=False)
    ccpark.add_session(conn, "s3", cwd="/home/me/dms", status="done", auto=False)
    # project is only set via extraction; set it directly for filter test
    conn.execute("UPDATE sessions SET project='regional-api-gateway' WHERE session_id='s1'")
    conn.execute("UPDATE sessions SET project='dms' WHERE session_id IN ('s2','s3')")
    conn.commit()
    assert [r["session_id"] for r in ccpark.list_sessions(conn, repo="regional", today=TODAY)] == ["s1"]
    assert [r["session_id"] for r in ccpark.list_sessions(conn, due=True, today=TODAY)] == ["s2"]
    assert len(ccpark.list_sessions(conn, all=True, today=TODAY)) == 3


def test_find_matches_across_columns_case_insensitive(conn):
    ccpark.add_session(conn, "s1", cwd="/tmp", note="waiting on POOL sizing", auto=False)
    ccpark.add_session(conn, "s2", cwd="/tmp2", recap="metrics landed", auto=False)
    assert [r["session_id"] for r in ccpark.find_sessions(conn, "pool")] == ["s1"]
    assert [r["session_id"] for r in ccpark.find_sessions(conn, "METRICS")] == ["s2"]
    assert ccpark.find_sessions(conn, "nomatch") == []
