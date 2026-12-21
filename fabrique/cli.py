"""The minimal CLI: next, claim, start, publish, status."""

import argparse
import getpass
import os
import sys

from .core.api import Pipeline
from .checks.registry import CheckRegistry
from .errors import FabriqueError


def _resolve(pipeline, ref):
    """Resolve a task reference: numeric id or exact name."""
    if ref.isdigit():
        rows = pipeline.conn.execute(
            "SELECT * FROM tasks WHERE id = ?", (int(ref),)
        ).fetchall()
    else:
        rows = pipeline.conn.execute(
            "SELECT * FROM tasks WHERE name = ?", (ref,)
        ).fetchall()
    if not rows:
        raise FabriqueError(f"no task matching {ref!r}")
    if len(rows) > 1:
        raise FabriqueError(f"task name {ref!r} is ambiguous; use the id")
    return rows[0]


def _build_parser():
    parser = argparse.ArgumentParser(
        prog="fabrique",
        description="The production tracker where the artists are agents.",
    )
    parser.add_argument(
        "--db",
        default=os.environ.get("FABRIQUE_DB", "fabrique.db"),
        help="SQLite file (default: ./fabrique.db or $FABRIQUE_DB)",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("next", help="print the next ready task")
    claim = sub.add_parser(
        "claim", help="claim a task; writes the versioned workspace copy"
    )
    claim.add_argument("task", help="task id or name")
    claim.add_argument(
        "--agent",
        default=os.environ.get("FABRIQUE_AGENT") or getpass.getuser(),
        help="assignee name (default: $FABRIQUE_AGENT or the OS user)",
    )
    start = sub.add_parser("start", help="move a claimed task to in_progress")
    start.add_argument("task", help="task id or name")
    publish = sub.add_parser(
        "publish", help="run the task type's checks and publish the version"
    )
    publish.add_argument("task", help="task id or name")
    sub.add_parser("status", help="list tasks, statuses, blockers, versions")
    imp = sub.add_parser(
        "import", help="import a plan file into the production graph"
    )
    imp.add_argument("plan", help="path to the plan JSON file")
    return parser


def main(argv=None):
    args = _build_parser().parse_args(argv)
    pipeline = Pipeline(args.db)
    try:
        if args.command == "next":
            task = pipeline.next_task()
            if task is None:
                print("no ready tasks")
            else:
                print(f"{task['id']}  {task['name']}  {task['task_type']}")
        elif args.command == "claim":
            task = _resolve(pipeline, args.task)
            print(pipeline.claim(task["id"], agent=args.agent))
        elif args.command == "start":
            task = _resolve(pipeline, args.task)
            pipeline.start(task["id"])
            print(f"{task['name']}  in_progress")
        elif args.command == "publish":
            task = _resolve(pipeline, args.task)
            registry = CheckRegistry()
            if len(registry) == 0:
                print(
                    "warning: no checks registered — this publish is UNVERIFIED",
                    file=sys.stderr,
                )
            results = pipeline.publish(task["id"], registry)
            for result in results:
                mark = "PASS" if result.passed else "FAIL"
                line = f"{mark}  {result.severity.value}  {result.name}"
                if result.detail:
                    line += f"  — {result.detail}"
                print(line)
            print("published  →  review")
        elif args.command == "status":
            for task in pipeline.status():
                line = f"{task['id']}  {task['name']}  {task['status']}"
                if task["assignee"]:
                    line += f"  [{task['assignee']}]"
                if task["blocker"]:
                    line += f"  BLOCKED: {task['blocker']}"
                print(line)
                for version in task["versions"]:
                    print(
                        f"    v{version['number']:03d}  {version['status']}"
                        f"  {version['path']}"
                    )
        elif args.command == "import":
            summary = pipeline.import_plan(args.plan)
            print(
                f"imported plan {summary['plan_id']}: {summary['shots']} shots,"
                f" {summary['assets']} assets, {summary['tasks']} tasks,"
                f" {summary['dependencies']} dependencies"
            )
    except FabriqueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    finally:
        pipeline.close()
    return 0
