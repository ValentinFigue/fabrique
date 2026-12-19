"""The pipeline API: the task graph is the queue.

The only writer to the database. Claim hands out a versioned workspace
copy — the master scene file is only ever read, never written.
"""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from . import db
from .checks import CheckContext, Severity
from .errors import (
    DependencyNotDone,
    FabriqueError,
    NoVersion,
    NotFound,
    PublishRejected,
)
from .status import TaskStatus, validate


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Pipeline:
    """The production tracker API over one SQLite file."""

    def __init__(self, db_path, workspace_root=None):
        self.db_path = Path(db_path)
        self.conn = db.connect(self.db_path)
        if workspace_root is None:
            workspace_root = self.db_path.parent / "workspace"
        self.workspace_root = Path(workspace_root)
        self._closed = False

    def close(self):
        if not self._closed:
            self.conn.close()
            self._closed = True

    # -- internals ------------------------------------------------------

    def _task(self, task_id):
        row = self.conn.execute(
            "SELECT * FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if row is None:
            raise NotFound(f"no task with id {task_id}")
        return row

    def _transition(self, task_id, target, **fields):
        """Validate and apply a status transition plus column updates."""
        task = self._task(task_id)
        validate(task_id, task["status"], target)
        sets = ["status = ?", "updated_at = ?"]
        values = [target, _now()]
        for key, value in fields.items():
            sets.append(f"{key} = ?")
            values.append(value)
        values.append(task_id)
        self.conn.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id = ?", values)

    # -- the queue --------------------------------------------------------

    def next_task(self):
        """The oldest todo task whose dependencies are all done, or None."""
        row = self.conn.execute(
            """
            SELECT t.* FROM tasks t
            WHERE t.status = 'todo'
              AND NOT EXISTS (
                  SELECT 1 FROM dependencies d
                  JOIN tasks dep ON dep.id = d.depends_on_task_id
                  WHERE d.task_id = t.id AND dep.status != 'done'
              )
            ORDER BY t.id
            LIMIT 1
            """
        ).fetchone()
        return dict(row) if row is not None else None

    # -- claim --------------------------------------------------------------

    def claim(self, task_id, agent):
        """Claim a ready task and write its versioned workspace copy.

        The agent receives a copy under workspace_root — never the master
        scene file, which this method only reads.
        """
        task = self._task(task_id)
        validate(task_id, task["status"], TaskStatus.CLAIMED.value)
        blocking = self.conn.execute(
            """
            SELECT dep.id FROM dependencies d
            JOIN tasks dep ON dep.id = d.depends_on_task_id
            WHERE d.task_id = ? AND dep.status != 'done'
            ORDER BY dep.id
            """,
            (task_id,),
        ).fetchall()
        if blocking:
            raise DependencyNotDone(task_id, blocking[0]["id"])
        number = self.conn.execute(
            "SELECT COALESCE(MAX(number), 0) + 1 AS n FROM versions WHERE task_id = ?",
            (task_id,),
        ).fetchone()["n"]
        shot = None
        if task["shot_id"] is not None:
            shot = self.conn.execute(
                "SELECT name, master_scene FROM shots WHERE id = ?", (task["shot_id"],)
            ).fetchone()
        if shot is not None:
            # Tasks nest under their shot: task names repeat across shots.
            workspace = (
                self.workspace_root / shot["name"] / task["name"] / f"v{number:03d}"
            )
        else:
            workspace = self.workspace_root / task["name"] / f"v{number:03d}"
        workspace.mkdir(parents=True, exist_ok=True)
        if shot is not None and shot["master_scene"]:
            master = Path(shot["master_scene"])
            shutil.copyfile(master, workspace / master.name)
        with self.conn:
            self.conn.execute(
                "INSERT INTO versions (task_id, number, path, status)"
                " VALUES (?, ?, ?, 'workspace')",
                (task_id, number, str(workspace)),
            )
            self._transition(task_id, TaskStatus.CLAIMED.value, assignee=agent)
        return workspace

    def start(self, task_id):
        """claimed → in_progress. Called by the agent worker (slice 4)."""
        with self.conn:
            self._transition(task_id, TaskStatus.IN_PROGRESS.value)

    # -- publish -------------------------------------------------------------

    def publish(self, task_id, registry):
        """Run the task type's checks; record results on the version row.

        Blocking failures refuse the publish: the version is marked
        rejected and the task stays in_progress. Otherwise the version is
        published and the task moves to review — always; review stays
        human (approve() is the human act).
        """
        task = self._task(task_id)
        version = self.conn.execute(
            "SELECT * FROM versions WHERE task_id = ? ORDER BY number DESC LIMIT 1",
            (task_id,),
        ).fetchone()
        if version is None:
            raise NoVersion(f"task {task_id} has no version — claim it first")
        validate(task_id, task["status"], TaskStatus.REVIEW.value)
        context = CheckContext(
            task=dict(task),
            version=dict(version),
            workspace=Path(version["path"]),
        )
        results = [
            check.run(context) for check in registry.for_task(task["task_type"])
        ]
        payload = json.dumps([r.to_dict() for r in results])
        failures = [
            r for r in results if r.severity is Severity.BLOCKING and not r.passed
        ]
        with self.conn:
            if failures:
                self.conn.execute(
                    "UPDATE versions SET status = 'rejected', check_results = ?"
                    " WHERE id = ?",
                    (payload, version["id"]),
                )
                self.conn.execute(
                    "UPDATE tasks SET updated_at = ? WHERE id = ?",
                    (_now(), task_id),
                )
            else:
                self.conn.execute(
                    "UPDATE versions SET status = 'published', check_results = ?,"
                    " published_at = ? WHERE id = ?",
                    (payload, _now(), version["id"]),
                )
                self._transition(task_id, TaskStatus.REVIEW.value)
        if failures:
            raise PublishRejected(task_id, failures)
        return results

    def approve(self, task_id):
        """review → done. The explicit human act; no CLI command in slice 1."""
        with self.conn:
            self._transition(task_id, TaskStatus.DONE.value)

    # -- blocking ------------------------------------------------------------

    def block(self, task_id, reason):
        """Any state → blocked. A blocked task must name its blocker."""
        if not reason or not reason.strip():
            raise FabriqueError("a blocked task must name its blocker")
        with self.conn:
            self._transition(
                task_id, TaskStatus.BLOCKED.value, blocker=reason.strip()
            )

    def requeue(self, task_id):
        """blocked → todo; clears the blocker and the assignee."""
        with self.conn:
            self._transition(
                task_id, TaskStatus.TODO.value, blocker=None, assignee=None
            )

    # -- reading --------------------------------------------------------------

    def tasks(self):
        """All tasks, oldest first."""
        return [
            dict(r) for r in self.conn.execute("SELECT * FROM tasks ORDER BY id")
        ]

    def status(self):
        """All tasks with their versions — what the CLI prints."""
        out = []
        for task in self.tasks():
            task["versions"] = [
                dict(v)
                for v in self.conn.execute(
                    "SELECT * FROM versions WHERE task_id = ? ORDER BY number",
                    (task["id"],),
                )
            ]
            out.append(task)
        return out
