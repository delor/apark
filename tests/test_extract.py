import os
import shutil
import ccpark

FIXT = os.path.join(os.path.dirname(__file__), "fixtures", "sample.jsonl")


def _projects_with(tmp_path, session_id):
    """Copy the fixture into a fake projects dir as <session_id>.jsonl."""
    proj = tmp_path / "projects" / "-home-me-git-regional-api-gateway"
    proj.mkdir(parents=True)
    shutil.copy(FIXT, proj / f"{session_id}.jsonl")
    return str(tmp_path / "projects")


def test_find_transcript(tmp_path):
    pdir = _projects_with(tmp_path, "sess-1")
    assert ccpark.find_transcript("sess-1", pdir).endswith("sess-1.jsonl")
    assert ccpark.find_transcript("nope", pdir) is None


def test_extract_metadata_last_value_wins_and_title_precedence(tmp_path):
    pdir = _projects_with(tmp_path, "sess-1")
    md = ccpark.extract_metadata("sess-1", pdir)
    assert md["cwd"] == "/home/me/git/regional-api-gateway"
    assert md["project"] == "regional-api-gateway"
    assert md["git_branch"] == "feat/x"
    assert md["title"] == "pool-sizing-investigation"  # custom beats ai
    assert md["last_prompt"] == "did http2 share the pool?"
    assert md["pr_number"] == 68
    assert md["pr_url"].endswith("/pull/68")


def test_extract_metadata_missing_transcript_returns_minimal(tmp_path):
    md = ccpark.extract_metadata("ghost", str(tmp_path / "projects"))
    assert md == {"session_id": "ghost"}


def test_detect_current_session_picks_newest(tmp_path):
    proj = tmp_path / "projects" / "-home-me-git-repo"
    proj.mkdir(parents=True)
    (proj / "old.jsonl").write_text("{}\n")
    newer = proj / "new.jsonl"
    newer.write_text("{}\n")
    os.utime(proj / "old.jsonl", (1000, 1000))
    os.utime(newer, (2000, 2000))
    assert ccpark.detect_current_session(str(tmp_path / "projects")) == "new"


def _write_transcript(tmp_path, lines):
    proj = tmp_path / "projects" / "-x"
    proj.mkdir(parents=True)
    (proj / "s.jsonl").write_text("".join(l + "\n" for l in lines))
    return str(tmp_path / "projects")


def test_extract_metadata_skips_head_sentinel(tmp_path):
    # "HEAD" is git's detached-HEAD sentinel, not a real branch name — a later
    # HEAD must not overwrite a real branch captured earlier.
    pdir = _write_transcript(tmp_path, [
        '{"cwd":"/x","gitBranch":"real-branch"}',
        '{"cwd":"/x","gitBranch":"HEAD"}',
    ])
    assert ccpark.extract_metadata("s", pdir).get("git_branch") == "real-branch"


def test_extract_metadata_head_only_yields_no_branch(tmp_path):
    pdir = _write_transcript(tmp_path, ['{"cwd":"/x","gitBranch":"HEAD"}'])
    assert "git_branch" not in ccpark.extract_metadata("s", pdir)


def test_current_git_branch(tmp_path):
    import subprocess
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "trunk", str(repo)], check=True)
    assert ccpark.current_git_branch(str(repo)) == "trunk"
    # a non-repo directory yields None, not a crash
    assert ccpark.current_git_branch(str(tmp_path)) is None
