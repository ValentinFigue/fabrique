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

MVP under construction. Slice 1 (pipeline core) is in; slice 2 (production planning) is next.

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

Tasks are seeded straight into SQLite for now; `fabrique import` (slice 2) will populate a production from a plan file. Claim writes a versioned workspace copy under `workspace/` — the master scene file is only ever read, never written. Publish runs the task type's checks from the registry: blocking checks fail the publish, advisory checks flag the version for review, and the results are recorded on the version row. The CLI ships with an empty registry and warns that the publish is unverified; the agent worker (slice 4) wires the real checks. Publish always lands in `review` — `Pipeline.approve()` is the human act that moves a task to `done`.
