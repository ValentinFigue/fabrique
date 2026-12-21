# fabrique

The production tracker for animation studios where the artists are agents.

Studio production trackers manage human artists on Blender, Maya, Houdini — task graphs, versions, statuses, reviews. **fabrique** manages *agents* on the same DCCs.

## The thesis in three lines

- **The task graph is the queue.** No assignment to negotiate: strict dependencies between tasks, and a `next` command that hands out the ready task.
- **Publish is verified, not declared.** Every published version must pass a mechanical contract — a low-sample proxy frame compared against a reference image — plus its task type's quality checks (file integrity, shot spec compliance, linked textures, frame completeness). Blocking checks fail the publish; advisory checks flag for human review. The version carries its own quality report.
- **Review stays human.** Routine work runs unattended; destructive operations (deleting, overwriting a master scene, re-topology) ask the human first, in front of the viewport.

## Architecture

An agnostic task graph (SQLite — zero dependencies, a single committable file) plus **DCC adapters**. An adapter exposes four things: scene state, operations, rendering, versioned save. Blender (`bpy`) first; Maya and Houdini later. The adapter is the seam — the task graph never learns Blender.

When an agent claims a task it receives a **versioned copy** of the scene, never the master file.

## Status

MVP under construction. Slice 1 (pipeline core) and slice 2 (production planning) are in; slice 3 (Blender adapter) is next.

The tracked MVP roadmap lives in [ROADMAP.md](ROADMAP.md).

### Slice 1 — what exists

SQLite schema (shots, assets, tasks, versions, dependencies, status flow), the claim/publish API with its check registry, the DCC adapter seam, and the minimal CLI. Python stdlib only — `python3 -m unittest discover -s tests -v` runs the suite.

```bash
python3 -m fabrique --db prod.db next        # the ready task, if any
python3 -m fabrique --db prod.db claim layout --agent me
python3 -m fabrique --db prod.db start layout
python3 -m fabrique --db prod.db publish layout
python3 -m fabrique --db prod.db status
```

Before slice 2, tasks were seeded straight into SQLite; `fabrique import` now populates a production from a plan file. Claim writes a versioned workspace copy under `workspace/` — the master scene file is only ever read, never written. Publish runs the task type's checks from the registry: blocking checks fail the publish, advisory checks flag the version for review, and the results are recorded on the version row. The CLI ships with an empty registry and warns that the publish is unverified; the agent worker (slice 4) wires the real checks. Publish always lands in `review` — `Pipeline.approve()` is the human act that moves a task to `done`.

### Slice 2 — production planning

A production enters the tracker through a declarative JSON plan, imported with `python3 -m fabrique --db prod.db import plan.json`. The plan holds a shared asset pool (a root-level `assets` array — assets used by many shots, each with its own tasks like model → rig) and sections of shots that link pool assets by name and carry their own tasks. Validation is all-or-nothing and names the problem (bad JSON, duplicate names, unknown references, dependency cycles); relative `master_scene` paths resolve against the plan file's directory. Dependencies reference tasks as a plain name (same shot or asset), `shot/task`, or `@asset/task`. Imports are strict: re-importing over existing shots or assets fails loudly rather than merging — to fix a plan, delete the imported rows or start a fresh database. Plan files carry production names: keep them local unless the production is meant to be public. Imported tasks carry their plan section (`tasks.plan_section`), which the production matrix (slice 6) will report against.
