"""The bpy-side bridge script, embedded as a constant source string.

Runs inside Blender (`--background --python`). Reads the JSON request file
whose path follows `--` in argv, executes one operation, and prints a
marker-delimited JSON response on stdout. All data arrives via the request
file; this source never interpolates user data.

Mutating operations save the working scene file: each bridge call is a fresh
Blender loading the scene from disk, so without a save the mutation would
evaporate. The adapter is always pointed at the workspace copy, never the
master scene file.
"""

BRIDGE_SOURCE = '''
import json
import os
import sys

import bpy

BEGIN = "FABRIQUE-RESPONSE-BEGIN"
END = "FABRIQUE-RESPONSE-END"


def scene_state(params):
    scene = bpy.context.scene
    return {
        "file_path": bpy.data.filepath,
        "frame_start": scene.frame_start,
        "frame_end": scene.frame_end,
        "fps": scene.render.fps,
        "width": scene.render.resolution_x,
        "height": scene.render.resolution_y,
        "objects": sorted(obj.name for obj in scene.objects),
    }


def apply_operation(params):
    op = params["operation"]
    scene = bpy.context.scene
    if op["type"] == "set_frame":
        scene.frame_set(int(op["frame"]))
    elif op["type"] == "set_resolution":
        scene.render.resolution_x = int(op["width"])
        scene.render.resolution_y = int(op["height"])
    else:
        raise ValueError("unknown operation: " + repr(op["type"]))
    bpy.ops.wm.save_mainfile()
    return {"applied": op["type"]}


def render_frame(params):
    # Proxy defaults: Cycles CPU (safe headless), low samples, half resolution.
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = int(params.get("samples", 16))
    scene.render.resolution_percentage = 50
    scene.frame_set(int(params["frame"]))
    scene.render.filepath = params["output_path"]
    scene.render.image_settings.file_format = "PNG"
    bpy.ops.render.render(write_still=True)
    # Blender may write the still at the exact filepath or with the frame
    # number inserted; return the path that actually exists.
    still = bpy.path.abspath(scene.render.filepath)
    framed = bpy.path.abspath(scene.render.frame_path(frame=scene.frame_current))
    written = still if os.path.exists(still) else framed
    return {"output_path": written}


def save_version(params):
    bpy.ops.wm.save_as_mainfile(filepath=params["path"])
    return {"path": bpy.data.filepath}


OPERATIONS = {
    "scene_state": scene_state,
    "apply_operation": apply_operation,
    "render_frame": render_frame,
    "save_version": save_version,
}


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    with open(argv[0]) as handle:
        request = json.load(handle)
    try:
        result = OPERATIONS[request["op"]](request.get("params", {}))
        response = {"result": result}
    except Exception as error:
        response = {"error": type(error).__name__ + ": " + str(error)}
    print(BEGIN)
    print(json.dumps(response))
    print(END)


main()
'''
