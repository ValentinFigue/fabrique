# fabrique

The production tracker for animation studios where the artists are agents.

Studio production trackers manage humans on Blender, Maya, Houdini — task graphs, versions, statuses, reviews. **fabrique** manages *agents* on the same DCCs, with the discipline that comes with it.

## The thesis in three lines

- **The task graph is the queue.** No assignment to negotiate like with humans: strict dependencies, and a `next` that takes the ready task.
- **Publish verified, not declared.** Every published version passes a mechanical contract — a proxy frame compared against the reference. aether's `verify:`, generalized to production.
- **Review stays human.** Trust modes replace artist approvals: the mechanical in `full`, the destructive in `manual`, with the human in front of the viewport.

## Architecture

An agnostic task graph (SQLite — zero dependencies, committable file) + **DCC adapters**. The adapter exposes four things: scene state, operations, rendering, versioned save. Blender (`bpy`) today; Maya, Houdini tomorrow. The adapter is the seam; the graph never learns Blender.

Built with [aether](https://github.com/ValentinFigue/aether) 2.0.1 as the discipline layer: critiqued plans, swarm campaigns, `strict_verify`, production matrix at close-out.

## Status

MVP under construction. Slice 1: the pipeline core — SQLite (shots, assets, tasks, versions, dependencies, status flow) and the claim/publish API.
