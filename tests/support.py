"""Shared seeding helpers for the test suite."""

import tempfile
from pathlib import Path

from fabrique.core.api import Pipeline


def make_tmp(test):
    """A fresh temp directory; cleaned up after the test."""
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    return Path(tmp.name)


def make_pipeline(test):
    """A Pipeline on a fresh temp database; cleaned up after the test."""
    tmp = make_tmp(test)
    pipeline = Pipeline(tmp / "fabrique.db")
    test.addCleanup(pipeline.close)
    return pipeline, tmp


def add_shot(pipeline, name="shot010", master_scene=None, **spec):
    cols = {
        "width": 1920,
        "height": 1080,
        "fps": 24,
        "frame_start": 1,
        "frame_end": 48,
    }
    cols.update(spec)
    cur = pipeline.conn.execute(
        """
        INSERT INTO shots (name, master_scene, width, height, fps, frame_start, frame_end)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            name,
            master_scene,
            cols["width"],
            cols["height"],
            cols["fps"],
            cols["frame_start"],
            cols["frame_end"],
        ),
    )
    pipeline.conn.commit()
    return cur.lastrowid


def add_task(pipeline, name, task_type="layout", shot_id=None, asset_id=None, deps=()):
    cur = pipeline.conn.execute(
        "INSERT INTO tasks (name, task_type, shot_id, asset_id) VALUES (?, ?, ?, ?)",
        (name, task_type, shot_id, asset_id),
    )
    task_id = cur.lastrowid
    for dep in deps:
        pipeline.conn.execute(
            "INSERT INTO dependencies (task_id, depends_on_task_id) VALUES (?, ?)",
            (task_id, dep),
        )
    pipeline.conn.commit()
    return task_id


def task_row(pipeline, task_id):
    return pipeline.conn.execute(
        "SELECT * FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()
