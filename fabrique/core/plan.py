"""Plan file format and validation — pure, no database access.

A plan is a declarative JSON document: a root asset pool (assets shared by
many shots, each with their own tasks) and sections of shots (each linking
pool assets and carrying their own tasks). Validation is all-or-nothing:
load_plan() returns a validated Plan or raises PlanError naming the problem.

Dependency references resolve here: a plain name means a task of the same
container (shot or asset), "shot/task" a task of another shot, "@asset/task"
a task of an asset. Anything unresolvable is an error that says so. Relative
master_scene paths resolve against the plan file's directory.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from ..errors import PlanError


@dataclass(frozen=True)
class PlanTask:
    name: str
    type: str
    asset: str | None  # shot tasks only: pool asset name
    depends_on: tuple  # of (kind, container, name); kind: "shot" | "asset"


@dataclass(frozen=True)
class PlanAsset:
    name: str
    type: str
    tasks: tuple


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
    assets: tuple  # pool asset names linked to the shot
    tasks: tuple


@dataclass(frozen=True)
class Plan:
    production: str | None
    path: Path
    assets: tuple
    shots: tuple


@dataclass
class _RawTask:
    kind: str  # "shot" or "asset"
    container: str  # shot name or asset name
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


@dataclass
class _AssetBuilder:
    name: str
    type: str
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


def _parse_tasks(raw_list, kind, container, where, pool_names=None, linked=None):
    tasks = []
    names = set()
    for raw in raw_list:
        if not isinstance(raw, dict):
            _fail(where, "task must be an object")
        name = _req_str(raw, "name", where)
        t_where = f"{where} task {name!r}"
        if name in names:
            _fail(t_where, f"duplicate task name in {kind} {container!r}")
        names.add(name)
        asset = None
        if kind == "shot":
            asset = _opt_str(raw, "asset", t_where)
            if asset is not None:
                if asset not in pool_names:
                    _fail(t_where, f"unknown asset {asset!r} in the plan pool")
                if asset not in linked:
                    _fail(t_where,
                          f"asset {asset!r} is not linked to shot {container!r}")
        elif raw.get("asset") is not None:
            _fail(t_where, "asset tasks cannot reference an asset")
        tasks.append(
            _RawTask(kind, container, name, _req_str(raw, "type", t_where),
                     asset, _opt_list(raw, "depends_on", t_where))
        )
    return tasks


def _parse_asset(raw, where, pool_names):
    if not isinstance(raw, dict):
        _fail(where, "asset must be an object")
    name = _req_str(raw, "name", where)
    a_where = f"{where} asset {name!r}"
    if name in pool_names:
        _fail(a_where, "duplicate asset name in the plan pool")
    pool_names.add(name)
    tasks = _parse_tasks(_opt_list(raw, "tasks", a_where), "asset", name, a_where)
    return _AssetBuilder(name, _req_str(raw, "type", a_where), tasks)


def _parse_shot(raw, section_name, s_where, plan_dir, shot_names, pool_names):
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
    links = []
    linked = set()
    for asset_name in _opt_list(raw, "assets", where):
        if not isinstance(asset_name, str) or not asset_name.strip():
            _fail(where, f"invalid asset link {asset_name!r}")
        if asset_name not in pool_names:
            _fail(where, f"unknown asset {asset_name!r} in the plan pool")
        if asset_name in linked:
            _fail(where, f"duplicate asset link {asset_name!r}")
        linked.add(asset_name)
        links.append(asset_name)
    tasks = _parse_tasks(_req_list(raw, "tasks", where), "shot", name, where,
                         pool_names=pool_names, linked=linked)
    return _ShotBuilder(name, section_name, master, width, height, fps,
                        frame_start, frame_end, tuple(links), tasks)


def _resolve_ref(ref, task, index, t_where):
    if not isinstance(ref, str) or not ref.strip():
        _fail(t_where, f"invalid dependency reference {ref!r}")
    if ref.startswith("@"):
        kind, target = "asset", ref[1:]
    elif "/" in ref:
        kind, target = "shot", ref
    else:
        key = (task.kind, task.container, ref)
        if key not in index:
            _fail(t_where, f"unknown dependency {ref!r} in {task.kind}"
                  f" {task.container!r} (use \"shot/task\" or \"@asset/task\""
                  " for cross-container references)")
        return key
    container, _, name = target.partition("/")
    key = (kind, container, name)
    if key not in index:
        _fail(t_where, f"unknown dependency {ref!r}")
    return key


def _resolve_dependencies(shots, assets, where):
    """Resolve every depends_on to (kind, container, name) triples."""
    index = {}
    for asset in assets:
        for task in asset.tasks:
            index[("asset", asset.name, task.name)] = task
    for shot in shots:
        for task in shot.tasks:
            index[("shot", shot.name, task.name)] = task
    resolved = {}
    for tasks in [a.tasks for a in assets] + [s.tasks for s in shots]:
        for task in tasks:
            t_where = (f"{where} {task.kind} {task.container!r}"
                       f" task {task.name!r}")
            resolved[(task.kind, task.container, task.name)] = tuple(
                _resolve_ref(ref, task, index, t_where)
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
                names = " -> ".join(f"{k}:{c}/{n}" for k, c, n in cycle)
                _fail(where, f"dependency cycle: {names}")
            if color.get(dep) is None:
                visit(dep, path + [dep])
        color[node] = black

    for node in resolved:
        if color.get(node) is None:
            visit(node, [node])


def _freeze_task(task, resolved):
    return PlanTask(task.name, task.type, task.asset,
                    resolved[(task.kind, task.container, task.name)])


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

    pool_names = set()
    assets = [
        _parse_asset(raw_asset, where, pool_names)
        for raw_asset in _opt_list(raw, "assets", where)
    ]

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
                                     path.parent, shot_names, pool_names))

    resolved = _resolve_dependencies(shots, assets, where)
    _check_acyclic(resolved, where)
    return Plan(
        production,
        path,
        tuple(
            PlanAsset(a.name, a.type,
                      tuple(_freeze_task(t, resolved) for t in a.tasks))
            for a in assets
        ),
        tuple(
            PlanShot(s.name, s.section, s.master_scene, s.width, s.height,
                     s.fps, s.frame_start, s.frame_end, s.assets,
                     tuple(_freeze_task(t, resolved) for t in s.tasks))
            for s in shots
        ),
    )
