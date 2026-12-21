"""CLI round-trips: next, claim, start, publish, status over a real DB."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from fabrique.cli import main
from tests.support import add_shot, add_task, make_pipeline


class CliTests(unittest.TestCase):
    def setUp(self):
        self.pipeline, self.tmp = make_pipeline(self)
        self.db = str(self.tmp / "fabrique.db")

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--db", self.db, *argv])
        return code, out.getvalue(), err.getvalue()

    def test_next_with_no_ready_tasks(self):
        code, out, _ = self.run_cli("next")
        self.assertEqual(code, 0)
        self.assertIn("no ready tasks", out)

    def test_unknown_task_exits_nonzero(self):
        code, _, err = self.run_cli("claim", "nope")
        self.assertEqual(code, 1)
        self.assertIn("no task matching", err)

    def test_round_trip(self):
        shot = add_shot(self.pipeline)
        add_task(self.pipeline, "layout", shot_id=shot)

        code, out, _ = self.run_cli("next")
        self.assertEqual(code, 0)
        self.assertIn("layout", out)

        code, out, _ = self.run_cli("claim", "layout", "--agent", "agent-1")
        self.assertEqual(code, 0)
        workspace = Path(out.strip())
        self.assertTrue(workspace.is_dir())
        self.assertEqual(workspace.name, "v001")

        code, out, _ = self.run_cli("start", "layout")
        self.assertEqual(code, 0)
        self.assertIn("in_progress", out)

        code, out, err = self.run_cli("publish", "layout")
        self.assertEqual(code, 0)
        self.assertIn("UNVERIFIED", err)
        self.assertIn("review", out)

        code, out, _ = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn("layout", out)
        self.assertIn("review", out)
        self.assertIn("v001", out)
        self.assertIn("published", out)

    def test_status_shows_the_blocker(self):
        shot = add_shot(self.pipeline)
        task = add_task(self.pipeline, "layout", shot_id=shot)
        self.pipeline.claim(task, agent="agent-1")
        self.pipeline.block(task, "missing reference image")
        code, out, _ = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn("blocked", out)
        self.assertIn("BLOCKED: missing reference image", out)

    def test_publish_from_claimed_is_refused(self):
        shot = add_shot(self.pipeline)
        add_task(self.pipeline, "layout", shot_id=shot)
        self.run_cli("claim", "layout", "--agent", "agent-1")
        code, _, err = self.run_cli("publish", "layout")
        self.assertEqual(code, 1)
        self.assertIn("cannot move from claimed to review", err)


    def test_import_round_trip(self):
        plan = {
            "production": "demo",
            "sections": [
                {
                    "name": "opening",
                    "shots": [
                        {
                            "name": "shot010",
                            "width": 1920,
                            "height": 1080,
                            "fps": 24,
                            "frame_start": 1,
                            "frame_end": 48,
                            "tasks": [{"name": "layout", "type": "layout"}],
                        }
                    ],
                }
            ],
        }
        plan_path = self.tmp / "plan.json"
        plan_path.write_text(json.dumps(plan))
        code, out, _ = self.run_cli("import", str(plan_path))
        self.assertEqual(code, 0)
        self.assertIn("1 shots", out)
        self.assertIn("1 tasks", out)
        code, out, _ = self.run_cli("next")
        self.assertEqual(code, 0)
        self.assertIn("layout", out)

    def test_import_error_exits_nonzero(self):
        bad_path = self.tmp / "bad.json"
        bad_path.write_text("{ not json")
        code, _, err = self.run_cli("import", str(bad_path))
        self.assertEqual(code, 1)
        self.assertIn("invalid JSON", err)


if __name__ == "__main__":
    unittest.main()
