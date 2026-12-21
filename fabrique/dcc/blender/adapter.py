"""BlenderAdapter — the DCC seam implemented over the headless bridge.

Point it at the workspace copy of a scene, never the master file:
mutating operations save the working file, and save_version writes a
new file leaving the source untouched.
"""

from pathlib import Path

from ..base import DCCAdapter, SceneState
from .bridge import BlenderRunner
from .script import BRIDGE_SOURCE


class BlenderAdapter(DCCAdapter):
    """DCCAdapter over the headless bridge (D4-a)."""

    def __init__(self, scene, runner=None):
        self.scene = Path(scene)
        self.runner = runner or BlenderRunner()

    def _call(self, op, **params):
        request = {"op": op, "params": params}
        return self.runner.run(BRIDGE_SOURCE, request, scene=self.scene)

    def scene_state(self):
        result = self._call("scene_state")
        return SceneState(
            file_path=result["file_path"],
            frame_start=result["frame_start"],
            frame_end=result["frame_end"],
            fps=result["fps"],
            width=result["width"],
            height=result["height"],
            objects=tuple(result["objects"]),
        )

    def apply_operation(self, operation):
        self._call(
            "apply_operation",
            operation={"type": operation.type, **operation.params},
        )

    def render_frame(self, frame, output_path):
        result = self._call(
            "render_frame", frame=frame, output_path=str(output_path)
        )
        return Path(result["output_path"])

    def save_version(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        result = self._call("save_version", path=str(path))
        return Path(result["path"])
