#!/usr/bin/env python3
"""ccpark — park Claude Code sessions and resume them later."""
import argparse
import datetime
import glob
import json
import os
import shlex
import sqlite3
import sys

DB_ENV = "CCPARK_DB"
DEFAULT_DB = "~/.ccpark/ccpark.db"
PROJECTS_DIR = os.path.expanduser("~/.claude/projects")
SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT    NOT NULL UNIQUE,
    cwd          TEXT    NOT NULL,
    project      TEXT,
    title        TEXT,
    last_prompt  TEXT,
    git_branch   TEXT,
    pr_number    INTEGER,
    pr_url       TEXT,
    note         TEXT,
    recap        TEXT,
    status       TEXT    NOT NULL DEFAULT 'waiting'
                         CHECK (status IN ('waiting','active','done')),
    check_back   TEXT,
    tags         TEXT,
    created_at   TEXT    NOT NULL,
    updated_at   TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_status     ON sessions(status);
CREATE INDEX IF NOT EXISTS idx_sessions_check_back ON sessions(check_back);
CREATE INDEX IF NOT EXISTS idx_sessions_project    ON sessions(project);
"""


def db_path():
    return os.environ.get(DB_ENV) or os.path.expanduser(DEFAULT_DB)


def connect(path=None):
    path = path or db_path()
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return conn


def now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


def find_transcript(session_id, projects_dir=PROJECTS_DIR):
    matches = glob.glob(os.path.join(projects_dir, "*", f"{session_id}.jsonl"))
    return matches[0] if matches else None


def extract_metadata(session_id, projects_dir=PROJECTS_DIR):
    md = {"session_id": session_id}
    path = find_transcript(session_id, projects_dir)
    if not path:
        return md
    cwd = git_branch = ai_title = custom_title = last_prompt = None
    pr_number = pr_url = None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if d.get("cwd"):
                cwd = d["cwd"]
            if d.get("gitBranch"):
                git_branch = d["gitBranch"]
            t = d.get("type")
            if t == "ai-title" and d.get("aiTitle"):
                ai_title = d["aiTitle"]
            elif t == "custom-title" and d.get("customTitle"):
                custom_title = d["customTitle"]
            elif t == "last-prompt" and d.get("lastPrompt"):
                last_prompt = d["lastPrompt"]
            elif t == "pr-link":
                pr_number = d.get("prNumber", pr_number)
                pr_url = d.get("prUrl", pr_url)
    if cwd:
        md["cwd"] = cwd
        md["project"] = os.path.basename(cwd.rstrip("/"))
    if git_branch:
        md["git_branch"] = git_branch
    title = custom_title or ai_title
    if title:
        md["title"] = title
    if last_prompt:
        md["last_prompt"] = last_prompt
    if pr_number is not None:
        md["pr_number"] = pr_number
    if pr_url:
        md["pr_url"] = pr_url
    return md


def detect_current_session(projects_dir=PROJECTS_DIR):
    files = glob.glob(os.path.join(projects_dir, "*", "*.jsonl"))
    if not files:
        return None
    latest = max(files, key=os.path.getmtime)
    return os.path.splitext(os.path.basename(latest))[0]
