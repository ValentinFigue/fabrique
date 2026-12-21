"""The versioned-copy-on-claim rule, tested from the first test.

Agents never touch the master scene file: claim writes a versioned
workspace copy, and the master stays byte-identical with an unchanged
mtime through claim, start and publish.
"""

import unittest

from fabrique.checks.registry import CheckRegistry
from tests.support import add_shot, add_task, make_pipeline


class WorkspaceCopyTests(unittest.TestCase):
    def setUp(self):
        self.pipeline, self.tmp = make_pipeline(self)
        self.master = self.tmp / "shot010_master.blend"
        self.master.write_bytes(b"MASTER SCENE v1")
        self.shot = add_shot(self.pipeline, master_scene=str(self.master))
        self.task = add_task(self.pipeline, "layout", shot_id=self.shot)

    def test_claim_writes_a_versioned_copy(self):
        workspace = self.pipeline.claim(self.task, agent="agent-1")
        self.assertTrue(workspace.is_dir())
        self.assertEqual(workspace.parent.name, "layout")
        self.assertEqual(workspace.parent.parent.name, "shot010")
        self.assertEqual(workspace.name, "v001")
        copy = workspace / self.master.name
        self.assertTrue(copy.exists())
        self.assertEqual(copy.read_bytes(), b"MASTER SCENE v1")
        version = self.pipeline.conn.execute(
            "SELECT * FROM versions WHERE task_id = ?", (self.task,)
        ).fetchone()
        self.assertEqual(version["number"], 1)
        self.assertEqual(version["status"], "workspace")
        self.assertEqual(version["path"], str(workspace))

    def test_master_is_never_touched(self):
        before_bytes = self.master.read_bytes()
        before_mtime = self.master.stat().st_mtime_ns
        self.pipeline.claim(self.task, agent="agent-1")
        self.pipeline.start(self.task)
        self.pipeline.publish(self.task, CheckRegistry())
        self.assertEqual(self.master.read_bytes(), before_bytes)
        self.assertEqual(self.master.stat().st_mtime_ns, before_mtime)

    def test_second_claim_gets_the_next_version(self):
        self.pipeline.claim(self.task, agent="agent-1")
        self.pipeline.block(self.task, "waiting on reference")
        self.pipeline.requeue(self.task)
        workspace = self.pipeline.claim(self.task, agent="agent-2")
        self.assertEqual(workspace.name, "v002")

    def test_no_master_scene_means_an_empty_workspace(self):
        shot = add_shot(self.pipeline, name="shot020")
        task = add_task(self.pipeline, "layout_b", shot_id=shot)
        workspace = self.pipeline.claim(task, agent="agent-1")
        self.assertTrue(workspace.is_dir())
        self.assertEqual(workspace.parent.parent.name, "shot020")
        self.assertEqual(list(workspace.iterdir()), [])

    def test_same_task_name_on_two_shots_gets_distinct_workspaces(self):
        other_shot = add_shot(self.pipeline, name="shot020")
        other_task = add_task(self.pipeline, "layout", shot_id=other_shot)
        first = self.pipeline.claim(self.task, agent="agent-1")
        second = self.pipeline.claim(other_task, agent="agent-1")
        self.assertNotEqual(first, second)
        self.assertEqual(first.parent.parent.name, "shot010")
        self.assertEqual(second.parent.parent.name, "shot020")

    def test_asset_task_workspace_nests_under_the_asset(self):
        cursor = self.pipeline.conn.execute(
            "INSERT INTO assets (name, asset_type) VALUES ('char_hero', 'character')")
        asset_id = cursor.lastrowid
        self.pipeline.conn.commit()
        task = add_task(self.pipeline, "model", task_type="modeling",
                        asset_id=asset_id)
        workspace = self.pipeline.claim(task, agent="agent-1")
        self.assertEqual(workspace.parent.name, "model")
        self.assertEqual(workspace.parent.parent.name, "char_hero")
        self.assertEqual(workspace.name, "v001")
        self.assertEqual(list(workspace.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
