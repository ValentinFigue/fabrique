"""The pipeline API: the task graph is the queue.

The only writer to the database. Claim hands out a versioned workspace
copy — the master scene file is only ever read, never written.
"""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from . import db
from ..checks.registry import CheckContext, Severity
from ..errors import (
    DependencyNotDone,
    FabriqueError,
    NoVersion,
    NotFound,
    PlanError,
    PublishRejected,
)
from .plan import load_plan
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
        container = None
        master = None
        if task["shot_id"] is not None:
            shot = self.conn.execute(
                "SELECT name, master_scene FROM shots WHERE id = ?",
                (task["shot_id"],),
            ).fetchone()
            if shot is not None:
                container, master = shot["name"], shot["master_scene"]
        elif task["asset_id"] is not None:
            asset = self.conn.execute(
                "SELECT name FROM assets WHERE id = ?", (task["asset_id"],)
            ).fetchone()
            if asset is not None:
                container = asset["name"]
        if container is not None:
            # Tasks nest under their shot or asset: names repeat across them.
            workspace = (self.workspace_root / container / task["name"]
                         / f"v{number:03d}")
        else:
            workspace = self.workspace_root / task["name"] / f"v{number:03d}"
        workspace.mkdir(parents=True, exist_ok=True)
        if master:
            master_path = Path(master)
            shutil.copyfile(master_path, workspace / master_path.name)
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

    def publish(self, task_id, registry, adapter=None):
        """Run the task type's checks; record results on the version row.

        Blocking failures refuse the publish: the version is marked
        rejected and the task stays in_progress. Otherwise the version is
        published and the task moves to review — always; review stays
        human (approve() is the human act). The optional adapter is
        threaded into the check context for DCC-inspecting checks.
        """
        task = self._task(task_id)
        version = self.conn.execute(
            "SELECT * FROM versions WHERE task_id = ? ORDER BY number DESC LIMIT 1",
            (task_id,),
        ).fetchone()
        if version is None:
            raise NoVersion(f"task {task_id} has no version — claim it first")
        validate(task_id, task["status"], TaskStatus.REVIEW.value)
        shot = None
        if task["shot_id"] is not None:
            shot = self.conn.execute(
                "SELECT * FROM shots WHERE id = ?", (task["shot_id"],)
            ).fetchone()
        context = CheckContext(
            task=dict(task),
            version=dict(version),
            workspace=Path(version["path"]),
            shot=dict(shot) if shot is not None else None,
            adapter=adapter,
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

    def send_back(self, task_id):
        """review → in_progress; the human sends a task back for rework."""
        with self.conn:
            self._transition(task_id, TaskStatus.IN_PROGRESS.value)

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

    # -- import --------------------------------------------------------------

    def import_plan(self, path):
        """Import a validated plan file into the graph, all-or-nothing.

        The whole plan is validated before anything is written; any error
        raises PlanError and leaves the database untouched. Conflicts with
        existing rows fail strictly, naming the conflict — no silent updates.
        """
        plan = load_plan(path)
        with self.conn:
            cursor = self.conn.execute(
                "INSERT INTO plans (production, path) VALUES (?, ?)",
                (plan.production, str(plan.path)),
            )
            plan_id = cursor.lastrowid
            task_ids = {}
            asset_ids = {}
            counts = {"assets": 0, "shots": 0, "tasks": 0, "dependencies": 0}
            # the shared asset pool first: shots link to these assets
            for asset in plan.assets:
                if self.conn.execute(
                    "SELECT 1 FROM assets WHERE name = ?", (asset.name,)
                ).fetchone():
                    raise PlanError(
                        f"asset {asset.name!r} already exists in the database"
                    )
                cursor = self.conn.execute(
                    "INSERT INTO assets (name, asset_type) VALUES (?, ?)",
                    (asset.name, asset.type),
                )
                asset_ids[asset.name] = cursor.lastrowid
                counts["assets"] += 1
                for task in asset.tasks:
                    cursor = self.conn.execute(
                        "INSERT INTO tasks (name, task_type, asset_id, plan_id)"
                        " VALUES (?, ?, ?, ?)",
                        (task.name, task.type, asset_ids[asset.name], plan_id),
                    )
                    task_ids[("asset", asset.name, task.name)] = cursor.lastrowid
                    counts["tasks"] += 1
            for shot in plan.shots:
                if self.conn.execute(
                    "SELECT 1 FROM shots WHERE name = ?", (shot.name,)
                ).fetchone():
                    raise PlanError(
                        f"shot {shot.name!r} already exists in the database"
                    )
                cursor = self.conn.execute(
                    "INSERT INTO shots (name, master_scene, width, height, fps,"
                    " frame_start, frame_end) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (shot.name, shot.master_scene, shot.width, shot.height,
                     shot.fps, shot.frame_start, shot.frame_end),
                )
                shot_id = cursor.lastrowid
                counts["shots"] += 1
                for asset_name in shot.assets:
                    self.conn.execute(
                        "INSERT INTO shot_assets (shot_id, asset_id) VALUES (?, ?)",
                        (shot_id, asset_ids[asset_name]),
                    )
                for task in shot.tasks:
                    cursor = self.conn.execute(
                        "INSERT INTO tasks (name, task_type, shot_id, asset_id,"
                        " plan_id, plan_section) VALUES (?, ?, ?, ?, ?, ?)",
                        (task.name, task.type, shot_id,
                         asset_ids.get(task.asset), plan_id, shot.section),
                    )
                    task_ids[("shot", shot.name, task.name)] = cursor.lastrowid
                    counts["tasks"] += 1
            for asset in plan.assets:
                for task in asset.tasks:
                    for kind, container, name in task.depends_on:
                        self.conn.execute(
                            "INSERT INTO dependencies (task_id, depends_on_task_id)"
                            " VALUES (?, ?)",
                            (task_ids[("asset", asset.name, task.name)],
                             task_ids[(kind, container, name)]),
                        )
                        counts["dependencies"] += 1
            for shot in plan.shots:
                for task in shot.tasks:
                    for kind, container, name in task.depends_on:
                        self.conn.execute(
                            "INSERT INTO dependencies (task_id, depends_on_task_id)"
                            " VALUES (?, ?)",
                            (task_ids[("shot", shot.name, task.name)],
                             task_ids[(kind, container, name)]),
                        )
                        counts["dependencies"] += 1
        return {"plan_id": plan_id, **counts}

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
