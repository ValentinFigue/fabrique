"""SQLite connection and schema — zero dependencies, one committable file.

The schema is plain DDL in one place so the database file stays
diffable and the DDL itself reviewable. The API in api.py is the only
writer; this module only opens and initializes.
"""

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS shots (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    master_scene TEXT,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    fps INTEGER NOT NULL,
    frame_start INTEGER NOT NULL,
    frame_end INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    asset_type TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS shot_assets (
    shot_id INTEGER NOT NULL REFERENCES shots(id),
    asset_id INTEGER NOT NULL REFERENCES assets(id),
    PRIMARY KEY (shot_id, asset_id)
);

CREATE TABLE IF NOT EXISTS plans (
    id INTEGER PRIMARY KEY,
    production TEXT,
    path TEXT NOT NULL,
    imported_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY,
    shot_id INTEGER REFERENCES shots(id),
    asset_id INTEGER REFERENCES assets(id),
    name TEXT NOT NULL,
    task_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'todo'
        CHECK (status IN ('todo', 'claimed', 'in_progress', 'review', 'done', 'blocked')),
    assignee TEXT,
    blocker TEXT,
    plan_id INTEGER REFERENCES plans(id),
    plan_section TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (shot_id IS NOT NULL OR asset_id IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS dependencies (
    task_id INTEGER NOT NULL REFERENCES tasks(id),
    depends_on_task_id INTEGER NOT NULL REFERENCES tasks(id),
    PRIMARY KEY (task_id, depends_on_task_id)
);

CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY,
    task_id INTEGER NOT NULL REFERENCES tasks(id),
    number INTEGER NOT NULL,
    path TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'workspace'
        CHECK (status IN ('workspace', 'published', 'rejected')),
    check_results TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    published_at TEXT,
    UNIQUE (task_id, number)
);
"""


def connect(path):
    """Open the database at path, initializing and migrating as needed."""
    conn = sqlite3.connect(str(Path(path)))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn):
    """Idempotent migrations for databases created by older slices."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
    if "plan_id" not in columns:
        conn.execute(
            "ALTER TABLE tasks ADD COLUMN plan_id INTEGER REFERENCES plans(id)"
        )
    if "plan_section" not in columns:
        conn.execute("ALTER TABLE tasks ADD COLUMN plan_section TEXT")
    asset_columns = {row[1] for row in conn.execute("PRAGMA table_info(assets)")}
    if "shot_id" in asset_columns:
        # Slice-1 databases linked each asset to a single shot; backfill the
        # join table so shared assets keep their links.
        conn.execute(
            "INSERT OR IGNORE INTO shot_assets (shot_id, asset_id)"
            " SELECT shot_id, id FROM assets WHERE shot_id IS NOT NULL"
        )
    conn.commit()
