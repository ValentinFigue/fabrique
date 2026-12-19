"""Plan file format and validation — pure, no database access.

A plan is a declarative JSON document: sections → shots → assets → tasks →
dependencies. Validation is all-or-nothing: load_plan() returns a validated
Plan or raises PlanError naming the problem. Dependency references resolve
here: a plain name means a task of the same shot, "shot/task" a cross-shot
reference; anything unresolvable is an error that says so. Relative
master_scene paths resolve against the plan file's directory.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from .errors import PlanError


@dataclass(frozen=True)
class PlanAsset:
    name: str
    type: str


@dataclass(frozen=True)
class PlanTask:
    name: str
    type: str
    asset: str | None
    depends_on: tuple  # of (shot_name, task_name), resolved


@dataclass(frozen=True)
class PlanShot:
    name: str
    section: str
    master_scene: str | None
    width: int
    height: int
    fps: int
    frame_start: int
    frame_end: int
    assets: tuple
    tasks: tuple


@dataclass(frozen=True)
class Plan:
    production: str | None
    path: Path
    shots: tuple


@dataclass
class _RawTask:
    name: str
    type: str
    asset: str | None
    depends_on: list  # raw reference strings, resolved later


@dataclass
class _ShotBuilder:
    name: str
    section: str
    master_scene: str | None
    width: int
    height: int
    fps: int
    frame_start: int
    frame_end: int
    assets: tuple
    tasks: list


def _fail(where, message):
    raise PlanError(f"{where}: {message}")


def _req_str(obj, key, where):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        _fail(where, f"missing or invalid string field {key!r}")
    return value


def _opt_str(obj, key, where):
    value = obj.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        _fail(where, f"invalid string field {key!r}")
    return value


def _req_int(obj, key, where):
    value = obj.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(where, f"missing or invalid integer field {key!r}")
    return value


def _req_list(obj, key, where):
    value = obj.get(key)
    if not isinstance(value, list):
        _fail(where, f"missing or invalid list field {key!r}")
    return value


def _opt_list(obj, key, where):
    value = obj.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        _fail(where, f"invalid list field {key!r}")
    return value


def _parse_assets(shot, where):
    assets = []
    names = set()
    for raw in _opt_list(shot, "assets", where):
        if not isinstance(raw, dict):
            _fail(where, "asset must be an object")
        name = _req_str(raw, "name", where)
        a_where = f"{where} asset {name!r}"
        if name in names:
            _fail(a_where, "duplicate asset name in shot")
        names.add(name)
        assets.append(PlanAsset(name, _req_str(raw, "type", a_where)))
    return tuple(assets), names


def _parse_tasks(shot, where, asset_names):
    tasks = []
    names = set()
    for raw in _req_list(shot, "tasks", where):
        if not isinstance(raw, dict):
            _fail(where, "task must be an object")
        name = _req_str(raw, "name", where)
        t_where = f"{where} task {name!r}"
        if name in names:
            _fail(t_where, "duplicate task name in shot")
        names.add(name)
        asset = _opt_str(raw, "asset", t_where)
        if asset is not None and asset not in asset_names:
            _fail(t_where, f"unknown asset {asset!r} in shot")
        tasks.append(
            _RawTask(name, _req_str(raw, "type", t_where), asset,
                     _opt_list(raw, "depends_on", t_where))
        )
    return tasks


def _parse_shot(raw, section_name, s_where, plan_dir, shot_names):
    if not isinstance(raw, dict):
        _fail(s_where, "shot must be an object")
    name = _req_str(raw, "name", s_where)
    where = f"{s_where} shot {name!r}"
    if name in shot_names:
        _fail(where, "duplicate shot name")
    shot_names.add(name)
    master = _opt_str(raw, "master_scene", where)
    if master is not None and not Path(master).is_absolute():
        master = str(plan_dir / master)
    width = _req_int(raw, "width", where)
    height = _req_int(raw, "height", where)
    fps = _req_int(raw, "fps", where)
    frame_start = _req_int(raw, "frame_start", where)
    frame_end = _req_int(raw, "frame_end", where)
    if width <= 0 or height <= 0:
        _fail(where, "width and height must be positive")
    if fps <= 0:
        _fail(where, "fps must be positive")
    if frame_end < frame_start:
        _fail(where, "frame_end must be >= frame_start")
    assets, asset_names = _parse_assets(raw, where)
    tasks = _parse_tasks(raw, where, asset_names)
    return _ShotBuilder(name, section_name, master, width, height, fps,
                        frame_start, frame_end, assets, tasks)


def _resolve_ref(ref, shot_name, index, t_where):
    if not isinstance(ref, str) or not ref.strip():
        _fail(t_where, f"invalid dependency reference {ref!r}")
    if "/" in ref:
        dep_shot, _, dep_task = ref.partition("/")
        key = (dep_shot, dep_task)
        if key not in index:
            _fail(t_where, f"unknown dependency {ref!r}")
        return key
    key = (shot_name, ref)
    if key not in index:
        _fail(t_where, f"unknown dependency {ref!r} in shot {shot_name!r}"
              " (use \"shot/task\" for cross-shot references)")
    return key


def _resolve_dependencies(shots, where):
    """Resolve every depends_on to (shot_name, task_name) pairs."""
    index = {}
    for shot in shots:
        for task in shot.tasks:
            index[(shot.name, task.name)] = task
    resolved = {}
    for shot in shots:
        for task in shot.tasks:
            t_where = f"{where} shot {shot.name!r} task {task.name!r}"
            resolved[(shot.name, task.name)] = tuple(
                _resolve_ref(ref, shot.name, index, t_where)
                for ref in task.depends_on
            )
    return resolved


def _check_acyclic(resolved, where):
    gray, black = 1, 2
    color = {}

    def visit(node, path):
        color[node] = gray
        for dep in resolved[node]:
            if color.get(dep) == gray:
                cycle = path[path.index(dep):] + [dep]
                names = " -> ".join(f"{s}/{t}" for s, t in cycle)
                _fail(where, f"dependency cycle: {names}")
            if color.get(dep) is None:
                visit(dep, path + [dep])
        color[node] = black

    for node in resolved:
        if color.get(node) is None:
            visit(node, [node])


def _freeze(shot, resolved):
    tasks = tuple(
        PlanTask(t.name, t.type, t.asset, resolved[(shot.name, t.name)])
        for t in shot.tasks
    )
    return PlanShot(shot.name, shot.section, shot.master_scene, shot.width,
                    shot.height, shot.fps, shot.frame_start, shot.frame_end,
                    shot.assets, tasks)


def load_plan(path):
    """Read and validate the plan file at path; return a Plan.

    Raises PlanError naming the problem on any validation failure.
    """
    path = Path(path)
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError:
        raise PlanError(f"plan file not found: {path}") from None
    except json.JSONDecodeError as error:
        raise PlanError(f"{path}: invalid JSON: {error}") from None
    if not isinstance(raw, dict):
        raise PlanError(f"{path}: top level must be an object")
    where = f"plan {path.name}"
    production = _opt_str(raw, "production", where)
    sections = _req_list(raw, "sections", where)
    if not sections:
        _fail(where, "field 'sections' must not be empty")

    shots = []
    shot_names = set()
    for index, section in enumerate(sections):
        if not isinstance(section, dict):
            _fail(where, f"section #{index + 1} must be an object")
        section_name = _req_str(section, "name", f"{where} section #{index + 1}")
        s_where = f"{where} section {section_name!r}"
        for raw_shot in _req_list(section, "shots", s_where):
            shots.append(_parse_shot(raw_shot, section_name, s_where,
                                     path.parent, shot_names))

    resolved = _resolve_dependencies(shots, where)
    _check_acyclic(resolved, where)
    return Plan(production, path, tuple(_freeze(s, resolved) for s in shots))
