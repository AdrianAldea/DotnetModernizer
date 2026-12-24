"""Command line: `modernizer run <project>` and `modernizer resume <run-id>`."""

import argparse
import asyncio
import json
import signal
import sys
import uuid
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from .graph import build_graph
from .knowledge import KnowledgeBase
from .models import ModelError, create_generator
from .planner import PlanError
from .project import Project, ProjectError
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


def _ask_for_approval() -> bool:
    # asyncio replaces the Ctrl+C handler and only acts on it once this blocking input() returns.
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        return input("Approve this plan? [y/N] ").strip().lower() == "y"
    finally:
        signal.signal(signal.SIGINT, previous)


def _print_results(update: dict) -> None:
    for unit_id, result in (update.get("results") or {}).items():
        for entry in result["history"]:
            print(f"  attempt {entry['attempt']}    {unit_id} failed: {entry['failure'].splitlines()[0]}")
        evidence = f"failed: {result['level']}" if result["status"] == "escalated" else result["level"]
        print(f"  {result['status']:<12} {unit_id} ({evidence}, attempts: {result['attempts']})")


async def execute(settings: dict, run_id: str, *, auto_approve: bool) -> int:
    project = Project.load(Path(settings["project"]))
    generator = create_generator(settings["model"], project.root, project.root_namespace)
    # Lessons from recorded answers contain the solutions of the sample, which would flatter a live model.
    lessons = "lessons-replay.jsonl" if settings["model"] == "replay" else "lessons.jsonl"
    knowledge = KnowledgeBase(KNOWLEDGE, HOME / lessons)
    config = {"configurable": {"thread_id": run_id}, "recursion_limit": 1000, "max_concurrency": 4}

    async with AsyncSqliteSaver.from_conn_string(str(HOME / "runs.sqlite")) as saver, Toolbox() as tools:
        graph = build_graph(
            project, tools, generator, knowledge, max_attempts=settings["max_attempts"], checkpointer=saver
        )
        snapshot = await graph.aget_state(config)
        pending = None if snapshot.created_at else {}  # {} starts the run, None continues from its last checkpoint
        while pending is not None or snapshot.next:
            if snapshot.interrupts:
                _print_plan(snapshot.interrupts[0].value["plan"])
                if not auto_approve and not sys.stdin.isatty():
                    print(f"Waiting for approval. Continue with: modernizer resume {run_id} --yes")
                    return 0
                answer = auto_approve or _ask_for_approval()
                pending = Command(resume=answer)
            async for update in graph.astream(pending, config, stream_mode="updates"):
                for node, change in update.items():
                    if node in ("migrate", "dispatch") and change:
                        _print_results(change)
            pending = None
            snapshot = await graph.aget_state(config)
        state = snapshot.values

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
    resume = commands.add_parser("resume", help="Continue a paused or interrupted run")
    resume.add_argument("run_id")
    resume.add_argument("--yes", action="store_true")
    arguments = parser.parse_args()

    if arguments.command == "run":
        if arguments.max_attempts < 1:
            parser.error("--max-attempts must be at least 1")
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

    print(f"Run {run_id}")
    try:
        code = asyncio.run(execute(settings, run_id, auto_approve=arguments.yes))
    except* (
        ToolError,
        PlanError,
        ProjectError,
        ModelError,
        FileNotFoundError,
    ) as group:  # MCP task groups wrap every error
        error: BaseException = group
        while isinstance(error, BaseExceptionGroup):
            error = error.exceptions[0]
        print(f"Run stopped: {error}\nContinue with: modernizer resume {run_id}", file=sys.stderr)
        code = 2
    except* (KeyboardInterrupt, EOFError):  # Ctrl+C or Ctrl+D
        print(f"\nRun paused. Continue with: modernizer resume {run_id}", file=sys.stderr)
        code = 130
    except* Exception:  # for example a rate limit or a network error of a live model
        print(f"Run stopped unexpectedly. Continue with: modernizer resume {run_id}", file=sys.stderr)
        raise
    sys.exit(code)


if __name__ == "__main__":
    main()
