"""Command line: `modernizer run <project>` and `modernizer resume <run-id>`."""

import argparse
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from .graph import build_graph
from .knowledge import KnowledgeBase
from .models import create_generator
from .planner import PlanError
from .project import Project
from .report import write_report
from .tools import Toolbox, ToolError

HOME = Path(".modernizer")
KNOWLEDGE = Path(__file__).resolve().parents[2] / "knowledge"


def _print_plan(plan: list[dict]) -> None:
    print("\nMigration plan")
    for number, unit in enumerate(plan, 1):
        after = f" (after {', '.join(unit['depends_on'])})" if unit["depends_on"] else ""
        print(f"  {number}. {unit['id']} -> {unit['target']}{after}")
        for risk in unit["risks"]:
            print(f"       line {risk['line']}: {risk['description']}")
    print()


def _print_results(update: dict) -> None:
    for unit_id, result in (update.get("results") or {}).items():
        print(f"  {result['status']:<12} {unit_id} ({result['level']}, attempts: {result['attempts']})")


async def execute(settings: dict, run_id: str, *, resume: bool, auto_approve: bool) -> int:
    project = Project.load(Path(settings["project"]))
    generator = create_generator(settings["model"], project.root, project.root_namespace)
    knowledge = KnowledgeBase(KNOWLEDGE, HOME / "lessons.jsonl")
    config = {"configurable": {"thread_id": run_id}, "recursion_limit": 1000, "max_concurrency": 4}

    async with AsyncSqliteSaver.from_conn_string(str(HOME / "runs.sqlite")) as saver, Toolbox() as tools:
        graph = build_graph(
            project, tools, generator, knowledge, max_attempts=settings["max_attempts"], checkpointer=saver
        )
        pending = None if resume else {}
        while True:
            snapshot = await graph.aget_state(config)
            if snapshot.interrupts:
                _print_plan(snapshot.interrupts[0].value["plan"])
                if not auto_approve and not sys.stdin.isatty():
                    print(f"Waiting for approval. Continue with: modernizer resume {run_id} --yes")
                    return 0
                answer = auto_approve or input("Approve this plan? [y/N] ").strip().lower() == "y"
                pending = Command(resume=answer)
            elif resume and not snapshot.next:
                break
            async for update in graph.astream(pending, config, stream_mode="updates"):
                for node, change in update.items():
                    if node in ("migrate", "dispatch") and change:
                        _print_results(change)
            resume = True
            pending = None
        state = (await graph.aget_state(config)).values

    if not state.get("approved"):
        print("Plan rejected. Nothing was migrated.")
        return 0
    out = Path(settings["out"])
    summary = write_report(project.name, settings["model"], state["plan"], state["results"], out)
    print(f"\n{summary['passed']} of {summary['units']} units passed. Report: {out / 'report.md'}")
    return 0 if summary["passed"] == summary["units"] else 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="modernizer", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Start a migration")
    run.add_argument("project", type=Path)
    run.add_argument("--model", default="replay", help='"replay" or provider:model')
    run.add_argument("--max-attempts", type=int, default=3)
    run.add_argument("--out", type=Path, default=Path("out"))
    run.add_argument("--yes", action="store_true", help="Approve the plan without asking")
    run.add_argument(
        "--allow-unsafe-execution",
        action="store_true",
        help="Required for live models: generated code will be executed on this machine",
    )
    resume = commands.add_parser("resume", help="Continue a paused or interrupted run")
    resume.add_argument("run_id")
    resume.add_argument("--yes", action="store_true")
    arguments = parser.parse_args()

    if arguments.command == "run":
        if arguments.max_attempts < 1:
            parser.error("--max-attempts must be at least 1")
        if arguments.model != "replay" and not arguments.allow_unsafe_execution:
            parser.error(
                "a live model's code would be executed on this machine. Run inside a disposable "
                "container or VM and add --allow-unsafe-execution."
            )
        run_id = uuid.uuid4().hex[:8]
        settings = {
            "project": str(arguments.project.resolve()),
            "model": arguments.model,
            "max_attempts": arguments.max_attempts,
            "out": str(arguments.out.resolve()),
        }
        HOME.mkdir(exist_ok=True)
        (HOME / f"{run_id}.json").write_text(json.dumps(settings))
    else:
        run_id = Path(arguments.run_id).name
        path = HOME / f"{run_id}.json"
        if not path.exists():
            parser.error(f"unknown run: {run_id}")
        settings = json.loads(path.read_text())

    if not os.environ.get("SANDBOX_DATABASE_URL"):
        print("SANDBOX_DATABASE_URL is not set: SQL will be generated but not executed.")
    print(f"Run {run_id}")
    try:
        code = asyncio.run(execute(settings, run_id, resume=arguments.command == "resume", auto_approve=arguments.yes))
    except* (ToolError, PlanError, FileNotFoundError) as group:  # MCP task groups wrap every error
        error: BaseException = group
        while isinstance(error, BaseExceptionGroup):
            error = error.exceptions[0]
        print(f"Run stopped: {error}\nContinue with: modernizer resume {run_id}", file=sys.stderr)
        code = 2
    sys.exit(code)


if __name__ == "__main__":
    main()
