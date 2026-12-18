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

MVP under construction. Slice 1: the pipeline core — SQLite schema (shots, assets, tasks, versions, dependencies, status flow), the claim/publish API, and a minimal CLI.
