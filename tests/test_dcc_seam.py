"""The DCC adapter seam is defined before any adapter exists.

A stub proves the seam is implementable without any DCC; the ABC
refuses to instantiate until all four methods are provided.
"""

import tempfile
import unittest
from pathlib import Path

from fabrique.dcc.base import DCCAdapter, Operation, SceneState


class StubAdapter(DCCAdapter):
    """A minimal adapter over the filesystem — no bpy anywhere."""

    def __init__(self, root):
        self.root = Path(root)
        self.operations = []

    def scene_state(self):
        return SceneState(
            file_path=str(self.root / "scene.blend"),
            frame_start=1,
            frame_end=48,
            fps=24,
            width=1920,
            height=1080,
            objects=("camera", "hero"),
        )

    def apply_operation(self, operation):
        self.operations.append(operation)

    def render_frame(self, frame, output_path):
        output_path = Path(output_path)
        output_path.write_bytes(b"frame")
        return output_path

    def save_version(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"scene")
        return path


class SeamTests(unittest.TestCase):
    def test_abc_cannot_be_instantiated(self):
        with self.assertRaises(TypeError):
            DCCAdapter()

    def test_missing_methods_keep_the_class_abstract(self):
        class Incomplete(DCCAdapter):
            def scene_state(self):
                return None

        with self.assertRaises(TypeError):
            Incomplete()

    def test_stub_adapter_implements_the_seam(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = StubAdapter(tmp)
            state = adapter.scene_state()
            self.assertEqual(state.fps, 24)
            self.assertEqual(state.objects, ("camera", "hero"))
            adapter.apply_operation(Operation("set_frame", {"frame": 12}))
            self.assertEqual(adapter.operations[0].params["frame"], 12)
            rendered = adapter.render_frame(12, Path(tmp) / "f0012.png")
            self.assertTrue(rendered.exists())
            saved = adapter.save_version(Path(tmp) / "v001" / "scene.blend")
            self.assertTrue(saved.exists())


if __name__ == "__main__":
    unittest.main()
