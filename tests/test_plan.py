"""Plan file format, validation, migration and import tests."""

import json
import sqlite3
import unittest

from fabrique.core import db
from fabrique.errors import PlanError
from fabrique.core.plan import load_plan
from tests.support import make_pipeline, make_tmp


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
        "assets": [
            {
                "name": "char_hero",
                "type": "character",
                "tasks": [
                    {"name": "model", "type": "modeling"},
                    {"name": "rig", "type": "rigging", "depends_on": ["model"]},
                ],
            }
        ],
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
                        "assets": ["char_hero"],
                        "tasks": [
                            {"name": "layout", "type": "layout",
                             "asset": "char_hero",
                             "depends_on": ["@char_hero/rig"]},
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
            "assets": ["char_hero"],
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
        asset = plan.assets[0]
        self.assertEqual(asset.name, "char_hero")
        model, rig = asset.tasks
        self.assertEqual(rig.depends_on, (("asset", "char_hero", "model"),))
        shot = plan.shots[0]
        self.assertEqual(shot.section, "opening")
        self.assertEqual(shot.assets, ("char_hero",))
        self.assertTrue(shot.master_scene.endswith("scenes/shot010_master.blend"))
        layout, anim = shot.tasks
        self.assertEqual(layout.asset, "char_hero")
        self.assertEqual(layout.depends_on, (("asset", "char_hero", "rig"),))
        self.assertEqual(anim.depends_on, (("shot", "shot010", "layout"),))

    def test_cross_shot_dependency_resolves(self):
        plan = self.load(two_shot_plan())
        comp = plan.shots[1].tasks[0]
        self.assertEqual(comp.depends_on, (("shot", "shot010", "anim"),))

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

    def test_duplicate_task_name_in_asset(self):
        plan = minimal_plan()
        plan["assets"][0]["tasks"].append({"name": "model", "type": "modeling"})
        with self.assertRaises(PlanError, msg="duplicate task name"):
            self.load(plan)

    def test_duplicate_asset_name_in_pool(self):
        plan = minimal_plan()
        plan["assets"].append({"name": "char_hero", "type": "character"})
        with self.assertRaises(PlanError, msg="duplicate asset name"):
            self.load(plan)

    def test_unknown_asset_link(self):
        plan = minimal_plan()
        plan["sections"][0]["shots"][0]["assets"] = ["nope"]
        with self.assertRaises(PlanError, msg="unknown asset"):
            self.load(plan)

    def test_duplicate_asset_link(self):
        plan = minimal_plan()
        plan["sections"][0]["shots"][0]["assets"] = ["char_hero", "char_hero"]
        with self.assertRaises(PlanError, msg="duplicate asset link"):
            self.load(plan)

    def test_task_asset_must_be_in_pool(self):
        plan = minimal_plan()
        plan["sections"][0]["shots"][0]["tasks"][0]["asset"] = "nope"
        with self.assertRaises(PlanError, msg="unknown asset"):
            self.load(plan)

    def test_task_asset_must_be_linked_to_the_shot(self):
        plan = minimal_plan()
        plan["assets"].append({"name": "env_forest", "type": "environment"})
        plan["sections"][0]["shots"][0]["tasks"][0]["asset"] = "env_forest"
        with self.assertRaises(PlanError, msg="not linked"):
            self.load(plan)

    def test_asset_task_cannot_reference_an_asset(self):
        plan = minimal_plan()
        plan["assets"][0]["tasks"][0]["asset"] = "char_hero"
        with self.assertRaises(PlanError, msg="asset tasks cannot reference"):
            self.load(plan)

    def test_unknown_dependency_suggests_qualified_syntax(self):
        plan = minimal_plan()
        plan["sections"][0]["shots"][0]["tasks"][1]["depends_on"] = ["nope"]
        with self.assertRaises(PlanError) as cm:
            self.load(plan)
        self.assertIn("unknown dependency 'nope'", str(cm.exception))
        self.assertIn("shot/task", str(cm.exception))
        self.assertIn("@asset/task", str(cm.exception))

    def test_unknown_cross_shot_dependency(self):
        plan = two_shot_plan()
        plan["sections"][0]["shots"][1]["tasks"][0]["depends_on"] = ["shot999/x"]
        with self.assertRaises(PlanError, msg="unknown dependency"):
            self.load(plan)

    def test_unknown_asset_dependency(self):
        plan = minimal_plan()
        plan["sections"][0]["shots"][0]["tasks"][0]["depends_on"] = ["@nope/rig"]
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

    def test_cross_kind_cycle(self):
        plan = minimal_plan()
        plan["assets"][0]["tasks"][1]["depends_on"] = ["shot010/layout"]
        with self.assertRaises(PlanError) as cm:
            self.load(plan)
        self.assertIn("dependency cycle", str(cm.exception))
        self.assertIn("asset:char_hero/rig", str(cm.exception))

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
    """Databases created by slice 1 gain the new schema on connect."""

    OLD_SHOTS_DDL = """
    CREATE TABLE shots (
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
    """

    OLD_ASSETS_DDL = """
    CREATE TABLE assets (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        asset_type TEXT NOT NULL,
        shot_id INTEGER,
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    """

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

    def _old_database(self, path, with_assets=False):
        conn = sqlite3.connect(path)
        ddl = self.OLD_TASKS_DDL
        if with_assets:
            ddl = self.OLD_SHOTS_DDL + self.OLD_ASSETS_DDL + ddl
        conn.executescript(ddl)
        conn.execute(
            "INSERT INTO tasks (name, task_type) VALUES ('layout', 'layout')"
        )
        if with_assets:
            conn.execute(
                "INSERT INTO shots (name, width, height, fps, frame_start,"
                " frame_end) VALUES ('shot010', 1920, 1080, 24, 1, 48)"
            )
            conn.execute(
                "INSERT INTO assets (name, asset_type, shot_id)"
                " VALUES ('char_hero', 'character', 1)"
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
        self.assertIn("shot_assets", tables)
        row = migrated.execute(
            "SELECT name, plan_id, plan_section FROM tasks"
        ).fetchone()
        self.assertEqual(row["name"], "layout")
        self.assertIsNone(row["plan_id"])
        self.assertIsNone(row["plan_section"])

    def test_slice1_asset_links_backfill_the_join_table(self):
        tmp = make_tmp(self)
        path = tmp / "old.db"
        self._old_database(path, with_assets=True)
        migrated = db.connect(path)
        self.addCleanup(migrated.close)
        rows = migrated.execute(
            "SELECT shot_id, asset_id FROM shot_assets").fetchall()
        self.assertEqual(
            [(r["shot_id"], r["asset_id"]) for r in rows], [(1, 1)])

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
        self._old_database(path, with_assets=True)
        db.connect(path).close()
        second = db.connect(path)  # must not raise on an already-migrated DB
        self.addCleanup(second.close)
        rows = second.execute("SELECT COUNT(*) FROM shot_assets").fetchone()[0]
        self.assertEqual(rows, 1)  # backfill did not duplicate


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.pipeline, self.tmp = make_pipeline(self)
        self.master = self.tmp / "scenes" / "shot010_master.blend"
        self.master.parent.mkdir(parents=True)
        self.master.write_bytes(b"MASTER SCENE v1")

    def import_plan(self, data=None):
        path = write_plan(self.tmp, data if data is not None else minimal_plan())
        return self.pipeline.import_plan(path)

    def test_round_trip(self):
        summary = self.import_plan()
        self.assertEqual(summary["assets"], 1)
        self.assertEqual(summary["shots"], 1)
        self.assertEqual(summary["tasks"], 4)
        self.assertEqual(summary["dependencies"], 3)
        asset = self.pipeline.conn.execute("SELECT * FROM assets").fetchone()
        self.assertEqual(asset["name"], "char_hero")
        link = self.pipeline.conn.execute("SELECT * FROM shot_assets").fetchone()
        self.assertEqual(link["asset_id"], asset["id"])
        tasks = self.pipeline.conn.execute(
            "SELECT * FROM tasks ORDER BY id").fetchall()
        self.assertEqual([t["name"] for t in tasks],
                         ["model", "rig", "layout", "anim"])
        model, rig, layout, anim = tasks
        self.assertEqual(model["asset_id"], asset["id"])
        self.assertIsNone(model["shot_id"])
        self.assertIsNone(model["plan_section"])
        self.assertEqual(model["plan_id"], summary["plan_id"])
        self.assertEqual(layout["plan_section"], "opening")
        self.assertEqual(layout["asset_id"], asset["id"])
        plan_row = self.pipeline.conn.execute("SELECT * FROM plans").fetchone()
        self.assertEqual(plan_row["production"], "demo")
        # the graph runs: the asset task with no deps is first ready
        self.assertEqual(self.pipeline.next_task()["name"], "model")

    def test_asset_task_claim_gets_an_empty_workspace(self):
        self.import_plan()
        model = self.pipeline.conn.execute(
            "SELECT id FROM tasks WHERE name = 'model'").fetchone()
        workspace = self.pipeline.claim(model["id"], agent="agent-1")
        self.assertEqual(workspace.parent.name, "model")
        self.assertEqual(workspace.parent.parent.name, "char_hero")
        self.assertEqual(workspace.name, "v001")
        self.assertEqual(list(workspace.iterdir()), [])

    def test_shot_task_claim_copies_the_plan_master(self):
        plan = minimal_plan()
        plan["sections"][0]["shots"][0]["tasks"][0]["depends_on"] = []
        self.import_plan(plan)
        layout = self.pipeline.conn.execute(
            "SELECT id FROM tasks WHERE name = 'layout'").fetchone()
        workspace = self.pipeline.claim(layout["id"], agent="agent-1")
        self.assertEqual(workspace.parent.parent.name, "shot010")
        self.assertEqual(
            (workspace / self.master.name).read_bytes(), b"MASTER SCENE v1")

    def test_cross_shot_dependency_imported(self):
        self.import_plan(two_shot_plan())
        comp = self.pipeline.conn.execute(
            "SELECT id FROM tasks WHERE name = 'comp'").fetchone()
        anim = self.pipeline.conn.execute(
            "SELECT id FROM tasks WHERE name = 'anim'").fetchone()
        dep = self.pipeline.conn.execute(
            "SELECT 1 FROM dependencies WHERE task_id = ? AND depends_on_task_id = ?",
            (comp["id"], anim["id"])).fetchone()
        self.assertIsNotNone(dep)

    def test_asset_shared_by_two_shots(self):
        self.import_plan(two_shot_plan())
        count = self.pipeline.conn.execute(
            "SELECT COUNT(*) FROM shot_assets").fetchone()[0]
        self.assertEqual(count, 2)

    def test_reimport_conflict_fails_loudly(self):
        self.import_plan()
        with self.assertRaises(PlanError) as cm:
            self.import_plan()
        self.assertIn("already exists", str(cm.exception))
        count = self.pipeline.conn.execute(
            "SELECT COUNT(*) FROM plans").fetchone()[0]
        self.assertEqual(count, 1)

    def test_invalid_plan_writes_nothing(self):
        bad = minimal_plan()
        bad["sections"][0]["shots"][0]["tasks"][1]["depends_on"] = ["nope"]
        with self.assertRaises(PlanError):
            self.import_plan(bad)
        for table in ("plans", "assets", "shots", "tasks"):
            count = self.pipeline.conn.execute(
                f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            self.assertEqual(count, 0, table)

    def test_same_task_name_on_two_shots_imports(self):
        plan = two_shot_plan()
        plan["sections"][0]["shots"][1]["tasks"].append(
            {"name": "layout", "type": "layout"})
        summary = self.import_plan(plan)
        self.assertEqual(summary["tasks"], 6)
        names = [r["name"] for r in self.pipeline.conn.execute(
            "SELECT name FROM tasks ORDER BY id")]
        self.assertEqual(names.count("layout"), 2)


if __name__ == "__main__":
    unittest.main()
