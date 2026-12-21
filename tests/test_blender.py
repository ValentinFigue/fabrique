"""Headless bridge tests without Blender: protocol parsing, binary
discovery, and the runner against fake `blender` executables.

Integration tests against a real Blender are added with the adapter commit.
"""

import json
import stat
import subprocess
import unittest
from pathlib import Path

from fabrique.dcc.blender.adapter import BlenderAdapter
from fabrique.dcc.blender.bridge import (
    RESPONSE_BEGIN,
    RESPONSE_END,
    BlenderRunner,
    BridgeError,
    find_blender,
    parse_response,
)
from fabrique.dcc.base import Operation
from tests.support import make_tmp


def completed(stdout="", stderr="", returncode=0):
    return subprocess.CompletedProcess(
        args=["blender"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def fake_blender(tmp, body, name="blender"):
    """A fake `blender` executable running a Python body."""
    path = tmp / name
    path.write_text("#!/usr/bin/env python3\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


FAKE_ECHO = '''
import json
import sys
argv = sys.argv[sys.argv.index("--") + 1:]
with open(argv[0]) as handle:
    request = json.load(handle)
print("banner noise from fake blender")
print("FABRIQUE-RESPONSE-BEGIN")
print(json.dumps({"result": {"request": request, "argv": sys.argv}}))
print("FABRIQUE-RESPONSE-END")
'''

FAKE_SLOW = '''
import time
time.sleep(30)
'''


class ParseResponseTests(unittest.TestCase):
    def test_markers_survive_banner_noise(self):
        out = (
            "Blender 5.3.1\nRead blend file\n"
            + RESPONSE_BEGIN + "\n"
            + json.dumps({"result": {"a": 1}}) + "\n"
            + RESPONSE_END + "\n"
        )
        self.assertEqual(parse_response(completed(stdout=out)), {"a": 1})

    def test_missing_end_marker_is_an_error(self):
        out = RESPONSE_BEGIN + "\n" + '{"result": {"a": 1}}'
        with self.assertRaises(BridgeError, msg="no bridge response"):
            parse_response(completed(stdout=out))

    def test_malformed_json(self):
        out = RESPONSE_BEGIN + "\nnot json\n" + RESPONSE_END
        with self.assertRaises(BridgeError, msg="malformed"):
            parse_response(completed(stdout=out))

    def test_error_payload(self):
        out = (
            RESPONSE_BEGIN + "\n" + json.dumps({"error": "boom"})
            + "\n" + RESPONSE_END
        )
        with self.assertRaises(BridgeError, msg="bridge error: boom"):
            parse_response(completed(stdout=out))

    def test_nonzero_exit_with_valid_response(self):
        out = (
            RESPONSE_BEGIN + "\n" + json.dumps({"result": {}})
            + "\n" + RESPONSE_END
        )
        with self.assertRaises(BridgeError, msg="Blender exited 2"):
            parse_response(completed(stdout=out, returncode=2))


class FindBlenderTests(unittest.TestCase):
    def test_env_override_wins(self):
        tmp = make_tmp(self)
        binary = tmp / "my-blender"
        binary.write_text("x")
        found = find_blender(
            environ={"FABRIQUE_BLENDER": str(binary), "PATH": ""},
            macos_path="/nonexistent",
        )
        self.assertEqual(found, str(binary))

    def test_path_discovery(self):
        tmp = make_tmp(self)
        bindir = tmp / "bin"
        bindir.mkdir()
        (bindir / "blender").write_text("x")
        found = find_blender(
            environ={"PATH": str(bindir)}, macos_path="/nonexistent"
        )
        self.assertEqual(found, str(bindir / "blender"))

    def test_macos_fallback(self):
        tmp = make_tmp(self)
        binary = tmp / "Blender"
        binary.write_text("x")
        found = find_blender(environ={"PATH": ""}, macos_path=str(binary))
        self.assertEqual(found, str(binary))

    def test_not_found_raises(self):
        with self.assertRaises(BridgeError, msg="FABRIQUE_BLENDER"):
            find_blender(environ={"PATH": ""}, macos_path="/nonexistent/blender")


class RunnerTests(unittest.TestCase):
    def test_run_passes_the_request_file_and_scene(self):
        tmp = make_tmp(self)
        binary = fake_blender(tmp, FAKE_ECHO)
        runner = BlenderRunner(binary=binary, timeout=30)
        scene = tmp / "scene.blend"
        scene.write_bytes(b"fake")
        result = runner.run(
            "print('bridge')", {"operation": "scene_state"}, scene=scene
        )
        self.assertEqual(result["request"], {"operation": "scene_state"})
        self.assertIn(str(scene), result["argv"])
        self.assertIn("--background", result["argv"])

    def test_run_times_out(self):
        tmp = make_tmp(self)
        binary = fake_blender(tmp, FAKE_SLOW, name="slow-blender")
        runner = BlenderRunner(binary=binary, timeout=1)
        with self.assertRaises(BridgeError, msg="timed out"):
            runner.run("pass", {})


def blender_available():
    try:
        find_blender()
        return True
    except BridgeError:
        return False


@unittest.skipUnless(blender_available(), "no Blender binary found")
class BlenderIntegrationTests(unittest.TestCase):
    """Against a real Blender (5.3.1 locally; skips in CI)."""

    def setUp(self):
        self.tmp = make_tmp(self)
        self.scene = self.tmp / "scene.blend"
        runner = BlenderRunner(timeout=180)
        # bootstrap: create the first .blend headlessly, before any adapter
        bootstrap = (
            "import bpy; bpy.ops.wm.save_as_mainfile(filepath=r'%s')" % self.scene
        )
        completed = subprocess.run(
            [runner.binary, "--background", "--factory-startup",
             "--python-expr", bootstrap],
            capture_output=True, text=True, timeout=180,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr[-400:])
        self.adapter = BlenderAdapter(self.scene, runner=runner)

    def test_scene_state_reads_the_scene(self):
        state = self.adapter.scene_state()
        self.assertEqual(state.file_path, str(self.scene))
        self.assertEqual((state.width, state.height), (1920, 1080))
        self.assertEqual(state.fps, 24)
        self.assertEqual(state.frame_start, 1)
        self.assertIn("Cube", state.objects)

    def test_apply_operation_persists_to_the_working_file(self):
        self.adapter.apply_operation(
            Operation("set_resolution", {"width": 1280, "height": 720})
        )
        state = self.adapter.scene_state()
        self.assertEqual((state.width, state.height), (1280, 720))

    def test_save_version_leaves_the_source_untouched(self):
        before = self.scene.read_bytes()
        target = self.tmp / "versions" / "v001.blend"
        saved = self.adapter.save_version(target)
        self.assertTrue(saved.exists())
        self.assertEqual(self.scene.read_bytes(), before)

    def test_master_is_never_touched_through_the_adapter(self):
        # the load-bearing rule through the DCC seam: the adapter works on
        # the workspace copy, the master stays byte-identical
        master = self.tmp / "master.blend"
        master.write_bytes(self.scene.read_bytes())
        before = master.read_bytes()
        workspace = self.tmp / "workspace" / "shot010" / "layout" / "v001"
        workspace.mkdir(parents=True)
        copy = workspace / "scene.blend"
        copy.write_bytes(before)
        adapter = BlenderAdapter(copy, runner=BlenderRunner(timeout=180))
        adapter.apply_operation(
            Operation("set_resolution", {"width": 640, "height": 360})
        )
        self.assertEqual(master.read_bytes(), before)
        self.assertNotEqual(copy.read_bytes(), before)

    def test_render_frame_writes_a_png(self):
        adapter = BlenderAdapter(self.scene, runner=BlenderRunner(timeout=600))
        out = adapter.render_frame(1, self.tmp / "frame_0001.png")
        self.assertTrue(out.exists())
        self.assertGreater(out.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
