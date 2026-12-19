"""Plan file format and validation tests.

Import round-trip, provenance and migration tests are added with the
import and migration commits; this file starts with pure validation.
"""

import json
import sqlite3
import unittest

from fabrique import db
from fabrique.errors import PlanError
from fabrique.plan import load_plan
from tests.support import make_tmp


def write_plan(tmp, data, name="plan.json"):
    path = tmp / name
    if isinstance(data, str):
        path.write_text(data)
    else:
        path.write_text(json.dumps(data))
    return path


def minimal_plan():
    return {
        "production": "demo",
        "sections": [
            {
                "name": "opening",
                "shots": [
                    {
                        "name": "shot010",
                        "master_scene": "scenes/shot010_master.blend",
                        "width": 1920,
                        "height": 1080,
                        "fps": 24,
                        "frame_start": 1,
                        "frame_end": 48,
                        "assets": [{"name": "char_hero", "type": "character"}],
                        "tasks": [
                            {"name": "layout", "type": "layout",
                             "asset": "char_hero", "depends_on": []},
                            {"name": "anim", "type": "animation",
                             "depends_on": ["layout"]},
                        ],
                    }
                ],
            }
        ],
    }


def two_shot_plan():
    plan = minimal_plan()
    plan["sections"][0]["shots"].append(
        {
            "name": "shot020",
            "width": 1920,
            "height": 1080,
            "fps": 24,
            "frame_start": 1,
            "frame_end": 24,
            "tasks": [
                {"name": "comp", "type": "compositing",
                 "depends_on": ["shot010/anim"]},
            ],
        }
    )
    return plan


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = make_tmp(self)

    def load(self, data):
        return load_plan(write_plan(self.tmp, data))

    def test_valid_plan_loads(self):
        plan = self.load(minimal_plan())
        self.assertEqual(plan.production, "demo")
        self.assertEqual(len(plan.shots), 1)
        shot = plan.shots[0]
        self.assertEqual(shot.section, "opening")
        self.assertTrue(shot.master_scene.endswith("scenes/shot010_master.blend"))
        layout, anim = shot.tasks
        self.assertEqual(layout.asset, "char_hero")
        self.assertEqual(anim.depends_on, (("shot010", "layout"),))

    def test_cross_shot_dependency_resolves(self):
        plan = self.load(two_shot_plan())
        comp = plan.shots[1].tasks[0]
        self.assertEqual(comp.depends_on, (("shot010", "anim"),))

    def test_relative_master_scene_resolves_against_plan_dir(self):
        plan = self.load(minimal_plan())
        self.assertEqual(
            plan.shots[0].master_scene,
            str(self.tmp / "scenes" / "shot010_master.blend"),
        )

    def test_missing_file(self):
        with self.assertRaises(PlanError, msg="not found"):
            load_plan(self.tmp / "nope.json")

    def test_invalid_json(self):
        with self.assertRaises(PlanError, msg="invalid JSON"):
            self.load("{ not json")

    def test_top_level_must_be_object(self):
        with self.assertRaises(PlanError, msg="top level"):
            self.load([1, 2, 3])

    def test_sections_required_and_non_empty(self):
        with self.assertRaises(PlanError):
            self.load({"production": "demo"})
        with self.assertRaises(PlanError, msg="must not be empty"):
            self.load({"sections": []})

    def test_missing_required_field_names_the_task(self):
        plan = minimal_plan()
        del plan["sections"][0]["shots"][0]["tasks"][1]["type"]
        with self.assertRaises(PlanError) as cm:
            self.load(plan)
        self.assertIn("task 'anim'", str(cm.exception))
        self.assertIn("'type'", str(cm.exception))

    def test_duplicate_shot_name(self):
        plan = two_shot_plan()
        plan["sections"][0]["shots"][1]["name"] = "shot010"
        with self.assertRaises(PlanError, msg="duplicate shot name"):
            self.load(plan)

    def test_duplicate_task_name_in_shot(self):
        plan = minimal_plan()
        tasks = plan["sections"][0]["shots"][0]["tasks"]
        tasks.append({"name": "layout", "type": "layout"})
        with self.assertRaises(PlanError, msg="duplicate task name"):
            self.load(plan)

    def test_unknown_asset_reference(self):
        plan = minimal_plan()
        plan["sections"][0]["shots"][0]["tasks"][0]["asset"] = "nope"
        with self.assertRaises(PlanError, msg="unknown asset"):
            self.load(plan)

    def test_unknown_dependency_suggests_cross_shot_syntax(self):
        plan = minimal_plan()
        plan["sections"][0]["shots"][0]["tasks"][1]["depends_on"] = ["nope"]
        with self.assertRaises(PlanError) as cm:
            self.load(plan)
        self.assertIn("unknown dependency 'nope'", str(cm.exception))
        self.assertIn("shot/task", str(cm.exception))

    def test_unknown_cross_shot_dependency(self):
        plan = two_shot_plan()
        plan["sections"][0]["shots"][1]["tasks"][0]["depends_on"] = ["shot999/x"]
        with self.assertRaises(PlanError, msg="unknown dependency"):
            self.load(plan)

    def test_dependency_cycle_names_the_cycle(self):
        plan = minimal_plan()
        tasks = plan["sections"][0]["shots"][0]["tasks"]
        tasks[0]["depends_on"] = ["anim"]
        with self.assertRaises(PlanError) as cm:
            self.load(plan)
        self.assertIn("dependency cycle", str(cm.exception))
        self.assertIn("shot010/layout", str(cm.exception))
        self.assertIn("shot010/anim", str(cm.exception))

    def test_self_dependency_is_a_cycle(self):
        plan = minimal_plan()
        plan["sections"][0]["shots"][0]["tasks"][0]["depends_on"] = ["layout"]
        with self.assertRaises(PlanError, msg="dependency cycle"):
            self.load(plan)

    def test_frame_range_must_be_sane(self):
        plan = minimal_plan()
        plan["sections"][0]["shots"][0]["frame_end"] = 0
        with self.assertRaises(PlanError, msg="frame_end"):
            self.load(plan)

    def test_fps_must_be_positive(self):
        plan = minimal_plan()
        plan["sections"][0]["shots"][0]["fps"] = 0
        with self.assertRaises(PlanError, msg="fps"):
            self.load(plan)

    def test_bool_is_not_an_integer(self):
        plan = minimal_plan()
        plan["sections"][0]["shots"][0]["width"] = True
        with self.assertRaises(PlanError, msg="integer field 'width'"):
            self.load(plan)


class MigrationTests(unittest.TestCase):
    """Databases created by slice 1 gain the provenance columns on connect."""

    OLD_TASKS_DDL = """
    CREATE TABLE tasks (
        id INTEGER PRIMARY KEY,
        shot_id INTEGER,
        asset_id INTEGER,
        name TEXT NOT NULL,
        task_type TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'todo',
        assignee TEXT,
        blocker TEXT,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    """

    def _old_database(self, path):
        conn = sqlite3.connect(path)
        conn.executescript(self.OLD_TASKS_DDL)
        conn.execute(
            "INSERT INTO tasks (name, task_type) VALUES ('layout', 'layout')"
        )
        conn.commit()
        conn.close()

    def test_slice1_database_gains_provenance_columns(self):
        tmp = make_tmp(self)
        path = tmp / "old.db"
        self._old_database(path)
        migrated = db.connect(path)
        self.addCleanup(migrated.close)
        columns = {row[1] for row in migrated.execute("PRAGMA table_info(tasks)")}
        self.assertIn("plan_id", columns)
        self.assertIn("plan_section", columns)
        tables = {row[0] for row in migrated.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("plans", tables)
        row = migrated.execute(
            "SELECT name, plan_id, plan_section FROM tasks"
        ).fetchone()
        self.assertEqual(row["name"], "layout")
        self.assertIsNone(row["plan_id"])
        self.assertIsNone(row["plan_section"])

    def test_fresh_database_has_the_columns(self):
        tmp = make_tmp(self)
        conn = db.connect(tmp / "fresh.db")
        self.addCleanup(conn.close)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
        self.assertIn("plan_id", columns)
        self.assertIn("plan_section", columns)

    def test_migration_is_idempotent(self):
        tmp = make_tmp(self)
        path = tmp / "old.db"
        self._old_database(path)
        db.connect(path).close()
        second = db.connect(path)  # must not raise on an already-migrated DB
        self.addCleanup(second.close)


if __name__ == "__main__":
    unittest.main()
