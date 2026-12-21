"""Headless Blender bridge (D4-a) — binary discovery, runner, protocol.

The adapter shells out to `blender --background` per call and speaks a
marker-delimited JSON protocol on stdout. All operation data travels in the
JSON request file; the bridge script source is a constant and never
interpolates user data, so nothing is injected into Python source.

Binary discovery order: $FABRIQUE_BLENDER, then `blender` on PATH, then the
standard macOS app path. Tested against Blender 5.3.1.
"""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from .blender_bridge import BRIDGE_SOURCE
from .dcc import DCCAdapter, SceneState
from .errors import FabriqueError

RESPONSE_BEGIN = "FABRIQUE-RESPONSE-BEGIN"
RESPONSE_END = "FABRIQUE-RESPONSE-END"

MACOS_BLENDER = "/Applications/Blender.app/Contents/MacOS/Blender"


class BridgeError(FabriqueError):
    """A headless Blender call failed."""


def find_blender(environ=None, macos_path=MACOS_BLENDER):
    """Locate the Blender binary; raise BridgeError when none is found."""
    environ = os.environ if environ is None else environ
    candidates = [environ.get("FABRIQUE_BLENDER")]
    for directory in environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        candidate = Path(directory) / "blender"
        if candidate.is_file():
            candidates.append(str(candidate))
            break
    candidates.append(macos_path)
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise BridgeError(
        "no Blender binary found; set FABRIQUE_BLENDER to the Blender executable"
    )


def parse_response(completed):
    """Extract the marker-delimited JSON response from a completed call."""
    out = completed.stdout or ""
    begin = out.find(RESPONSE_BEGIN)
    end = out.find(RESPONSE_END)
    if begin == -1 or end == -1 or end < begin:
        detail = (completed.stderr or out)[-400:]
        raise BridgeError(
            f"no bridge response in Blender output"
            f" (exit {completed.returncode}): {detail}"
        )
    payload = out[begin + len(RESPONSE_BEGIN):end].strip()
    try:
        response = json.loads(payload)
    except json.JSONDecodeError:
        raise BridgeError(f"malformed bridge response: {payload[:200]}") from None
    if completed.returncode != 0:
        raise BridgeError(f"Blender exited {completed.returncode}: {response}")
    if response.get("error"):
        raise BridgeError(f"bridge error: {response['error']}")
    return response.get("result", {})


class BlenderRunner:
    """Runs one headless Blender call and returns the parsed response."""

    def __init__(self, binary=None, timeout=120):
        self.binary = binary or find_blender()
        self.timeout = timeout

    def run(self, script_source, request, scene=None):
        """Run the bridge script with a JSON request; return the result dict."""
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "bridge.py"
            script.write_text(script_source)
            request_path = Path(tmp) / "request.json"
            request_path.write_text(json.dumps(request))
            command = [self.binary, "--background", "--factory-startup"]
            if scene is not None:
                command.append(str(scene))
            command += ["--python", str(script), "--", str(request_path)]
            try:
                completed = subprocess.run(
                    command, capture_output=True, text=True, timeout=self.timeout
                )
            except subprocess.TimeoutExpired:
                raise BridgeError(
                    f"Blender call timed out after {self.timeout}s"
                ) from None
        return parse_response(completed)


class BlenderAdapter(DCCAdapter):
    """DCCAdapter over the headless bridge (D4-a).

    Point it at the workspace copy of a scene, never the master file:
    mutating operations save the working file, and save_version writes a
    new file leaving the source untouched.
    """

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
