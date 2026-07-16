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
