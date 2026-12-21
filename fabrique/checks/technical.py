"""Technical checks that inspect the scene through the DCC adapter.

Examples of the blocking technical checks the README thesis promises
(file opens cleanly, shot spec compliance). The agent worker (slice 4)
wires the full per-task-type registry; slice 3 ships the seam and these
examples.
"""

from .registry import Check, CheckRegistry, Severity


def scene_opens_cleanly(context):
    """Blocking: the scene yields a state through the wired adapter."""
    if context.adapter is None:
        return False, "no adapter wired into the check context"
    try:
        context.adapter.scene_state()
    except Exception as error:
        return False, f"scene state unreadable: {error}"
    return True, ""


def shot_spec_compliance(context):
    """Blocking: scene resolution, fps and frame range match the shot row."""
    if context.adapter is None or context.shot is None:
        return False, "no adapter or shot row in the check context"
    try:
        state = context.adapter.scene_state()
    except Exception as error:
        return False, f"scene state unreadable: {error}"
    shot = context.shot
    mismatches = []
    if (state.width, state.height) != (shot["width"], shot["height"]):
        mismatches.append(
            f"resolution {state.width}x{state.height}"
            f" != shot {shot['width']}x{shot['height']}"
        )
    if state.fps != shot["fps"]:
        mismatches.append(f"fps {state.fps} != shot {shot['fps']}")
    if (state.frame_start, state.frame_end) != (
        shot["frame_start"],
        shot["frame_end"],
    ):
        mismatches.append(
            f"frames {state.frame_start}-{state.frame_end}"
            f" != shot {shot['frame_start']}-{shot['frame_end']}"
        )
    return (not mismatches), "; ".join(mismatches)


def register_scene_checks(registry, *task_types):
    """Register the scene technical checks for the given task types."""
    for task_type in task_types:
        registry.register(
            task_type,
            Check("scene-opens-cleanly", Severity.BLOCKING, scene_opens_cleanly),
        )
        registry.register(
            task_type,
            Check("shot-spec-compliance", Severity.BLOCKING, shot_spec_compliance),
        )
    return registry
