"""Move .NET code forward: rewrite legacy files, or upgrade a solution to a newer .NET version."""

import argparse
import asyncio
import shlex
import signal
import sys
from pathlib import Path

from .evals import benchmark_problems, evaluate
from .project import initialize
from .runs import KNOWLEDGE, REPOSITORY, RunStore, advance, succeeded
from .tools import ToolError
from .upgrade.fixer import default_model
from .upgrade.frameworks import RECOMMENDED, label, parse_target
from .upgrade.report import group_findings

HOME = Path(".modernizer")
CASES = REPOSITORY / "evals" / "cases"


def _print_plan(plan: list[dict]) -> None:
    print("\nMigration plan")
    for number, unit in enumerate(plan, 1):
        after = f" (after {', '.join(unit['depends_on'])})" if unit["depends_on"] else ""
        print(f"  {number}. {unit['id']} -> {unit['target']}{after}")
        for risk in unit["risks"]:
            place = f"{risk['file']} line" if len(unit["sources"]) > 1 else "line"
            print(f"       {place} {risk['line']}: {risk['description']}")
    print()


def _print_event(event: dict) -> None:
    if "warning" in event:
        print(event["warning"])
    elif "result" in event:
        result = event["result"]
        print(f"  {result['status']:<12} {event['unit']} ({result['level']}, attempts: {result['attempts']})")


def _print_assessment(run: dict) -> None:
    plan = run["assessment"]
    print(f"\nUpgrade from {label(plan['source'])} to {label(plan['target'])}")
    if plan["warning"]:
        print(f"  Warning: {plan['warning']}")
    print("\n  Changes without AI")
    for change in plan["changes"]:
        print(f"    {change['file']}: {change['text']}")
    for name, change in plan["packages"].items():
        print(f"    {name}: {change['from']} becomes {change['to']}")
    if plan["findings"]:
        print("\n  Code that can behave differently in newer versions")
        for description, places in group_findings(plan["findings"]).items():
            count = sum(len(lines) for lines in places.values())
            first = next(f"{file}:{lines[0]}" for file, lines in places.items())
            print(f"    {description}: {first}" + (f" and {count - 1} more" if count > 1 else ""))
    if plan["manual"]:
        print("\n  Check by hand")
        for item in plan["manual"]:
            print(f"    {item['file']}: {item['text']}")
    print("\n  Compared before and after")
    for path in plan["tests"]:
        print(f"    Tests: {path}")
    for program in plan["programs"]:
        what = ", ".join(request["path"] for request in program["requests"]) or "output"
        print(f"    {' '.join([program['project'], *program['args']])}: {what}")
    if not plan["tests"] and not plan["programs"]:
        print("    Nothing. Add tests or --check, or behavior changes will go unnoticed.")
    print()


_STEPS = {
    "assessing": "Reading the solution",
    "baseline": "Running the old version twice, to learn what it does",
    "verifying": "Building and comparing the new version",
    "fixing": "Looking for a fix",
    "finishing": "Checking what remains",
}


def _print_upgrade_event(event: dict) -> None:
    if "warning" in event:
        print(event["warning"])
    elif event["step"] in _STEPS:
        attempt = f" (attempt {event['attempt']})" if event["attempt"] else ""
        print(f"  {_STEPS[event['step']]}{attempt}", flush=True)


def _ask_for_approval() -> bool:
    # asyncio replaces the Ctrl+C handler and only acts on it once this blocking input() returns.
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        return input("Approve this plan? [y/N] ").strip().lower() == "y"
    finally:
        signal.signal(signal.SIGINT, previous)


async def carry_out(store: RunStore, run_id: str, *, approve: bool) -> int:
    settings = store.load(run_id)
    is_upgrade = settings.kind == "upgrade"
    was_finished = (settings.out / "report.json").exists()
    on_event = _print_upgrade_event if is_upgrade else _print_event
    run = await advance(store, run_id, on_event=on_event)
    if run["status"] == "waiting":
        if is_upgrade:
            _print_assessment(run)
        else:
            _print_plan(run["plan"])
        if not approve and not sys.stdin.isatty():
            print(f"Waiting for approval. Continue with: modernizer resume {run_id} --yes")
            return 0
        answer = approve or _ask_for_approval()
        run = await advance(store, run_id, approve=answer, on_event=on_event)
    if run["status"] == "rejected":
        print("Plan rejected. Nothing was changed.")
        return 0
    report = settings.out / "report.md"
    if was_finished:
        print(f"This run is already finished. Report: {report}")
        return 0
    if is_upgrade:
        print(f"\n{run['evidence']}")
        if run["baseline_note"]:
            print(run["baseline_note"])
        for item in run["problems"][:10]:
            print(f"  Open: {item['file']} {item['code']} {item['message']}")
        print(f"Report: {report}")
        if run["outcome"] != "baseline_failed":
            print(
                f"To use it: cd {settings.project} && git switch -c upgrade && git apply {settings.out}/upgrade.patch"
            )
    else:
        summary = run["metrics"]
        print(f"\n{summary['passed']} of {summary['units']} units passed. Report: {report}")
        if not run["integration"]["ok"]:
            print("The accepted files do not work together. See the report.")
    return 0 if succeeded(run) else 1


async def run_evaluation(arguments: argparse.Namespace) -> int:
    outcomes, _, path = await evaluate(
        cases_dir=CASES,
        notes=KNOWLEDGE,
        out=arguments.out,
        model=arguments.model,
        sandbox=arguments.sandbox,
        max_attempts=arguments.max_attempts,
        repeats=arguments.repeats,
        only=arguments.only,
    )
    print(f"\n{path.read_text('utf-8')}\nSaved to {path}")
    if arguments.model == "replay":
        problems = benchmark_problems(outcomes)
        print("\n".join(["The benchmark is broken:", *problems]) if problems else "The benchmark is valid.")
        return 1 if problems else 0
    counted = [outcome for outcome in outcomes if outcome.setup == "with notes"]
    rate = sum(outcome.status == "passed" for outcome in counted) / len(counted)
    if rate < arguments.min_pass_rate:
        print(f"Pass rate {rate:.0%} is below the required {arguments.min_pass_rate:.0%}.")
        return 1
    return 0


def _parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--model", default="replay", help='"replay" or provider:model')
    shared.add_argument("--max-attempts", type=int, default=3)
    shared.add_argument(
        "--sandbox",
        choices=("docker", "local"),
        default="docker",
        help="docker isolates generated code; local runs it as your user",
    )
    shared.add_argument(
        "--allow-unsafe-execution",
        action="store_true",
        help="Required for a live model with the local sandbox",
    )
    parser = argparse.ArgumentParser(prog="modernizer", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Prepare an existing folder for migration")
    init.add_argument("project", type=Path)
    run = commands.add_parser("run", parents=[shared], help="Start a migration")
    run.add_argument("project", type=Path)
    run.add_argument("--out", type=Path, default=Path("out"), help="Parent folder; each run gets its own")
    run.add_argument("--yes", action="store_true", help="Approve the plan without asking")
    upgrade = commands.add_parser(
        "upgrade", help="Move a solution from .NET Framework, .NET Core or .NET to a newer version"
    )
    upgrade.add_argument("project", type=Path)
    upgrade.add_argument("--to", default=str(RECOMMENDED), help=f"Target version (default: {RECOMMENDED})")
    upgrade.add_argument("--model", help='provider:model to fix problems with, or "none" to only report them')
    upgrade.add_argument("--max-attempts", type=int, default=5)
    upgrade.add_argument(
        "--check",
        action="append",
        default=[],
        metavar="'PROJECT ARGS'",
        help="Program whose output must stay the same. Can be repeated",
    )
    upgrade.add_argument("--out", type=Path, default=Path("out"), help="Parent folder; each run gets its own")
    upgrade.add_argument("--yes", action="store_true", help="Approve the plan without asking")
    resume = commands.add_parser("resume", help="Continue a paused or interrupted run")
    resume.add_argument("run_id")
    resume.add_argument("--yes", action="store_true")
    serve = commands.add_parser("serve", parents=[shared], help="Open the web app")
    serve.add_argument("projects", type=Path, nargs="*", help="Projects to offer. More can be loaded in the page")
    serve.add_argument("--root", type=Path, default=Path.home(), help="The page can only load folders below this one")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--out", type=Path, default=Path("out"), help="Parent folder for results")
    measure = commands.add_parser("eval", parents=[shared], help="Measure a model on cases with known traps")
    measure.add_argument("--repeats", type=int, default=1, help="Models vary, so repeat for a tighter interval")
    measure.add_argument("--only", default="", help="Run only the cases whose name contains this text")
    measure.add_argument("--min-pass-rate", type=float, default=0.0, help="Fail below this rate, from 0 to 1")
    measure.add_argument("--out", type=Path, default=Path("evals/results"))
    return parser


def main() -> None:
    parser = _parser()
    arguments = parser.parse_args()
    if arguments.command == "init":
        try:
            project = initialize(arguments.project)
        except (ValueError, FileNotFoundError) as error:
            parser.error(str(error))
        kinds = [source["kind"] for source in project.sources()]
        print(f"Created {project.root / 'modernizer.json'}")
        print(f"Found {kinds.count('csharp')} C# and {kinds.count('sql')} SQL files.")
        print("Next: check the namespace and exclude list, then use --model, because there are no recorded answers.")
        return
    if arguments.command == "upgrade":
        return _start_upgrade(parser, arguments)
    if arguments.command != "resume":
        if arguments.max_attempts < 1:
            parser.error("--max-attempts must be at least 1")
        live = arguments.model != "replay"
        if live and arguments.sandbox == "local" and not arguments.allow_unsafe_execution:
            parser.error(
                "the local sandbox runs a live model's code as your user. Use --sandbox docker, or "
                "add --allow-unsafe-execution inside a disposable machine."
            )

    store, advice = RunStore(HOME), ""
    if arguments.command == "serve":
        try:
            from .web import serve
        except ImportError:
            parser.error("the web app needs an extra: uv sync --extra web")
        options = {"model": arguments.model, "sandbox": arguments.sandbox, "max_attempts": arguments.max_attempts}
        try:
            serve(store, arguments.projects, arguments.root, arguments.out, options, arguments.port)
        except (ValueError, FileNotFoundError) as error:
            parser.error(str(error))
        return
    if arguments.command == "eval":
        if arguments.repeats < 1:
            parser.error("--repeats must be at least 1")
        if arguments.model == "replay" and arguments.max_attempts < 2:
            parser.error("recorded answers need --max-attempts 2 or more")
        work = run_evaluation(arguments)
    else:
        if arguments.command == "run":
            options = {"model": arguments.model, "sandbox": arguments.sandbox, "max_attempts": arguments.max_attempts}
            run_id, _ = store.create(arguments.project, arguments.out, **options)
        else:
            run_id = arguments.run_id
            if run_id not in store.list():
                parser.error(f"unknown run: {run_id}")
        print(f"Run {run_id}")
        advice = f"\nContinue with: modernizer resume {run_id}"
        work = carry_out(store, run_id, approve=arguments.yes)
    _finish(work, advice)


def _start_upgrade(parser: argparse.ArgumentParser, arguments: argparse.Namespace) -> None:
    folder = arguments.project.resolve()
    if not folder.is_dir():
        parser.error(f"{folder} is not a folder")
    try:
        target = parse_target(arguments.to)
    except ValueError as error:
        parser.error(str(error))
    checks = []
    for text in arguments.check:
        project, *values = shlex.split(text)
        checks.append({"project": project, "args": values})
    model = default_model(folder, target, arguments.model)
    if arguments.model is None and model == "none":
        print("No --model was given, so problems will be reported but not fixed.")
    store = RunStore(HOME)
    options = {"kind": "upgrade", "target": target, "model": model, "checks": checks}
    run_id, _ = store.create(folder, arguments.out, max_attempts=arguments.max_attempts, **options)
    print(f"Run {run_id}")
    _finish(carry_out(store, run_id, approve=arguments.yes), f"\nContinue with: modernizer resume {run_id}")


def _finish(work, advice: str) -> None:
    try:
        code = asyncio.run(work)
    except* (ToolError, ValueError, FileNotFoundError) as group:  # MCP task groups wrap every error
        error: BaseException = group
        while isinstance(error, BaseExceptionGroup):
            error = error.exceptions[0]
        print(f"Stopped: {error}{advice}", file=sys.stderr)
        code = 2
    except* (KeyboardInterrupt, EOFError):  # Ctrl+C or Ctrl+D
        print(f"\nInterrupted.{advice}", file=sys.stderr)
        code = 130
    sys.exit(code)


if __name__ == "__main__":
    main()
