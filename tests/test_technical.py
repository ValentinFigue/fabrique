"""The adapter seam in the check context: technical checks through a
stub adapter, wired into publish."""

import json
import unittest

from fabrique.checks.registry import CheckRegistry
from fabrique.dcc.base import SceneState
from fabrique.errors import PublishRejected
from fabrique.checks.technical import register_scene_checks
from tests.support import add_shot, add_task, make_pipeline, task_row


def make_state(**overrides):
    state = {
        "file_path": "scene.blend",
        "frame_start": 1,
        "frame_end": 48,
        "fps": 24,
        "width": 1920,
        "height": 1080,
        "objects": ("Cube",),
    }
    state.update(overrides)
    return SceneState(**state)


class StubAdapter:
    """A DCCAdapter-shaped stub returning a canned scene state."""

    def __init__(self, state=None, error=None):
        self.state = state or make_state()
        self.error = error

    def scene_state(self):
        if self.error:
            raise self.error
        return self.state

    def apply_operation(self, operation):
        pass

    def render_frame(self, frame, output_path):
        return output_path

    def save_version(self, path):
        return path


class TechnicalCheckTests(unittest.TestCase):
    def setUp(self):
        self.pipeline, self.tmp = make_pipeline(self)
        self.shot = add_shot(self.pipeline)  # 1920x1080, 24 fps, frames 1-48
        self.task = add_task(
            self.pipeline, "layout", task_type="layout", shot_id=self.shot
        )

    def publish_with(self, adapter):
        self.pipeline.claim(self.task, agent="agent-1")
        self.pipeline.start(self.task)
        registry = register_scene_checks(CheckRegistry(), "layout")
        return self.pipeline.publish(self.task, registry, adapter=adapter)

    def version_results(self):
        version = self.pipeline.conn.execute("SELECT * FROM versions").fetchone()
        return json.loads(version["check_results"])

    def test_matching_scene_passes(self):
        self.publish_with(StubAdapter())
        self.assertEqual(task_row(self.pipeline, self.task)["status"], "review")
        names = [r["name"] for r in self.version_results()]
        self.assertEqual(names, ["scene-opens-cleanly", "shot-spec-compliance"])

    def test_spec_mismatch_fails_the_publish_with_detail(self):
        mismatched = StubAdapter(state=make_state(width=1280, height=720))
        with self.assertRaises(PublishRejected) as cm:
            self.publish_with(mismatched)
        self.assertEqual(
            [f.name for f in cm.exception.failures], ["shot-spec-compliance"]
        )
        results = self.version_results()
        detail = [r for r in results if r["name"] == "shot-spec-compliance"][0][
            "detail"
        ]
        self.assertIn("resolution", detail)
        self.assertEqual(task_row(self.pipeline, self.task)["status"], "in_progress")

    def test_unreadable_scene_fails_every_scene_check_loudly(self):
        broken = StubAdapter(error=RuntimeError("corrupt file"))
        with self.assertRaises(PublishRejected) as cm:
            self.publish_with(broken)
        self.assertEqual(
            [f.name for f in cm.exception.failures],
            ["scene-opens-cleanly", "shot-spec-compliance"],
        )
        detail = self.version_results()[0]["detail"]
        self.assertIn("corrupt file", detail)

    def test_no_adapter_fails_loudly_not_silently(self):
        with self.assertRaises(PublishRejected) as cm:
            self.publish_with(None)
        self.assertEqual(len(cm.exception.failures), 2)


if __name__ == "__main__":
    unittest.main()
