# Roadmap — fabrique MVP

The production tracker for animation studios where the artists are agents. Zero dependencies (Python stdlib only), one DCC, one pipeline, one user. The thesis lives in [README.md](README.md); this file tracks the MVP slices. The detailed working plan (with plan critiques) lives locally under `.aether/plans/` and is not committed.

## Slices

1. **Pipeline core** — *landed (PR #1, merged 2026-12-19)*. SQLite schema (shots, assets, tasks, versions, dependencies), status flow (todo → claimed → in_progress → review → done / blocked), claim/publish API with a check registry from day one, the DCC adapter seam as an ABC, and a minimal CLI (`next`, `claim`, `start`, `publish`, `status`). Claim writes a versioned workspace copy — agents never touch the master scene file.
2. **Production planning** — *landed (PR #2, merged 2026-12-21)*. The brief transposed into the production graph before anything executes: plan-first, as in aether. A declarative JSON plan — a shared asset pool (assets used by many shots, each with their own tasks) plus sections of shots linking those assets and carrying their own tasks — imported by `fabrique import plan.json`. The decomposition act stays human-led in the MVP; no task exists, and no agent executes, outside an imported, reviewable plan.
3. **Blender adapter** — *in progress*. The DCC seam implemented over a headless background bridge (decision D4-a; reason written in the slice plan: agents run unattended, no GUI guaranteed, deterministic and testable). A human-in-the-loop interactive add-on (D4-b) is recorded as a future candidate behind the same `DCCAdapter` ABC.
4. **Agent worker** — *planned*. The loop: claim a ready task, execute via the adapter, run the task type's checks, publish only if blocking checks pass. Routine tasks run unattended; destructive operations prompt the human first.
5. **Board** — *planned*. A single read-only HTML page over SQLite: the graph, statuses, versions, the blocked. No server framework; generated from the DB.
6. **Production matrix** — *planned*. The close-out report: plan section → task → published version → validated; holes named.

## Sequencing

One PR per slice, tests green between each. Slice 2 (planning) lands before any execution slice: no agent works a task that is not in an imported plan. Slices 3-4 are the riskiest (bpy threading: the bridge must serve from Blender's main loop via modal timers, or run headless — the choice and its reason get written down in slice 3).

## Findings

1. **Scope** — a production tracker is a big product; the MVP is one DCC, one pipeline, one user. Anything beyond slice 6 waits for real use.
2. **Risk** — scene files are the crown jewels: the versioned-copy-on-claim rule is load-bearing and tested from slice 1.
3. **Arch** — sqlite3 stdlib keeps the dependency count at zero; the DCC adapter seam is defined in slice 1's API before any adapter exists, so the graph never learns bpy.
4. **Discipline** — plan before execute, as in aether: the production plan is imported and reviewable before any agent claims a task.
5. **Visibility** — the repo is public (MIT): scene files, production databases, workspaces and client artifacts (briefs, production names) must never be committed; `.gitignore` carries the guardrails and a secrets scan runs over the full history before every push.

## Verification

- Every slice: its own tests + the full suite green — `python3 -m unittest discover -s tests -v` — plus CI on every push and pull request (`.github/workflows/ci.yml`).
- Slice 1: schema + status-flow tests (claim respects dependencies, publish requires a version, blocked tasks name their blocker), the master-untouched rule, blocking/advisory publish outcomes recorded on the version row, CLI round-trips.
- Slice 2: import round-trip — a plan file populates shots, assets, tasks and dependencies; `fabrique next` then hands out the first ready task.
