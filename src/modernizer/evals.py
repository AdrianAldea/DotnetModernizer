"""Measures what each part of the workflow adds, on cases with a known trap.

Every case is a one-file project. Each one also has two recorded answers: a tempting wrong one and a
correct one. `--model replay` plays them back, which tests the benchmark itself: the wrong answer must
be rejected and the correct one accepted.

One run with up to N attempts also shows the result for one attempt, so reflection needs no extra run.
"""

import asyncio
import json
import math
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from .graph import RETRIEVED_NOTES, analyze_projects, build_unit_graph, knowledge_query
from .knowledge import KnowledgeBase
from .models import create_generator
from .planner import build_plan
from .project import Project
from .tools import Toolbox, ToolError

SETUPS = ("without notes", "with notes")


@dataclass(frozen=True)
class Case:
    id: str
    trap: str
    notes: list[str]  # the notes that explain the trap; empty means the trap is not documented
    project: Project


@dataclass(frozen=True)
class Outcome:
    case: str
    setup: str
    repeat: int
    status: str  # passed, escalated, needs_review or error
    attempts: int
    input_tokens: int
    output_tokens: int
    failures: list[dict]


def load_cases(directory: Path, only: str = "") -> list[Case]:
    cases = []
    for path in sorted(directory.glob("*/case.json")):
        if only in path.parent.name:
            details = json.loads(path.read_text("utf-8"))
            cases.append(Case(path.parent.name, details["trap"], details["notes"], Project.load(path.parent)))
    return cases


async def load_units(cases: list[Case], tools: Toolbox) -> dict[str, dict]:
    """Analyze all cases once and return the single unit of each."""
    analyses = await analyze_projects({case.id: case.project for case in cases}, tools)
    units = {}
    for case in cases:
        for source in case.project.sources():
            if source["kind"] == "sql":
                found = await tools.call("analysis", "analyze_tsql", source=case.project.read(source["path"]))
                analyses[case.id][source["id"]] = found | source
        (units[case.id],) = build_plan(analyses[case.id], case.project)
    return units


async def run_case(
    case: Case, unit: dict, setup: str, repeat: int, model: str, tools: Toolbox, notes: Path, max_attempts: int
) -> Outcome:
    knowledge = KnowledgeBase(notes if setup == "with notes" else None, None)
    generator = create_generator(model, case.project.root, case.project.root_namespace)
    graph = build_unit_graph(case.project, tools, generator, knowledge, max_attempts)
    try:
        state = await graph.ainvoke({"unit": unit, "dependencies": {}})
    except Exception as error:  # a provider error must not be counted as a wrong answer
        failure = {"attempt": 0, "level": "error", "failure": f"{type(error).__name__}: {error}"}
        return Outcome(case.id, setup, repeat, "error", 0, 0, 0, [failure])
    result = state["results"][unit["id"]]
    usage = result["usage"]
    return Outcome(
        case.id,
        setup,
        repeat,
        result["status"],
        result["attempts"],
        usage.get("input_tokens", 0),
        usage.get("output_tokens", 0),
        result["history"],
    )


def retrieval(cases: list[Case], units: dict[str, dict], notes: Path) -> dict[str, bool]:
    """For every documented trap: is its note among the top results for the first attempt?"""
    knowledge = KnowledgeBase(notes, None)
    hits = {}
    for case in cases:
        if case.notes:
            query = knowledge_query(units[case.id], case.project.source_of(units[case.id]))
            found = {note.source for note in knowledge.search(query, RETRIEVED_NOTES)}
            hits[case.id] = set(case.notes) <= found
    return hits


def interval(passed: int, total: int) -> tuple[float, float]:
    """Wilson 95% interval. It stays honest for small samples and for 0% and 100%."""
    if total == 0:
        return 0.0, 1.0
    z, rate = 1.96, passed / total
    center = rate + z * z / (2 * total)
    margin = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total))
    scale = 1 + z * z / total
    return max(0.0, (center - margin) / scale), min(1.0, (center + margin) / scale)


def _rate(outcomes: list[Outcome], attempts: int) -> str:
    counted = [outcome for outcome in outcomes if outcome.status in ("passed", "escalated")]
    if not counted:
        return "-"
    passed = sum(outcome.status == "passed" and outcome.attempts <= attempts for outcome in counted)
    low, high = interval(passed, len(counted))
    return f"{passed}/{len(counted)} = {passed / len(counted):.0%} ({low:.0%} to {high:.0%})"


def render(model: str, max_attempts: int, cases: list[Case], outcomes: list[Outcome], hits: dict) -> str:
    lines = ["# Evaluation", "", f"Model: `{model}`. {len(cases)} cases. Date: {datetime.now(UTC):%Y-%m-%d}.", ""]
    if model == "replay":
        lines += ["> Recorded answers. This run tests the benchmark, not a model.", ""]
    documented = {case.id for case in cases if case.notes}
    header = f"| Setup | Cases | 1 attempt | Up to {max_attempts} attempts | Input tokens | Output tokens |"
    lines += ["Pass rate, with a 95% interval:", "", header, "|---|---|---|---|---|---|"]
    for setup in SETUPS:
        mine = [outcome for outcome in outcomes if outcome.setup == setup]
        groups = {
            "all": mine,
            "trap is in the notes": [outcome for outcome in mine if outcome.case in documented],
            "trap is not in the notes": [outcome for outcome in mine if outcome.case not in documented],
        }
        for label, group in groups.items():
            if group:
                tokens = f"{sum(o.input_tokens for o in group):,} | {sum(o.output_tokens for o in group):,}"
                lines.append(f"| {setup} | {label} | {_rate(group, 1)} | {_rate(group, max_attempts)} | {tokens} |")
    if hits:
        found = sum(hits.values())
        lines += [
            "",
            f"Retrieval: the right note is in the top {RETRIEVED_NOTES} for {found} of {len(hits)} documented traps.",
        ]
        lines += [f"Missed: {', '.join(case for case, hit in hits.items() if not hit)}."] if found < len(hits) else []
    not_counted = [outcome for outcome in outcomes if outcome.status not in ("passed", "escalated")]
    if not_counted:
        lines += ["", f"**Not counted: {len(not_counted)} runs that ended in an error or could not be checked.**"]
    lines += ["", "| Case | Trap | " + " | ".join(SETUPS) + " |", "|---|---|" + "---|" * len(SETUPS)]
    for case in cases:
        cells = []
        for setup in SETUPS:
            mine = [outcome for outcome in outcomes if (outcome.case, outcome.setup) == (case.id, setup)]
            cells.append(", ".join(f"attempt {o.attempts}" if o.status == "passed" else o.status for o in mine))
        lines.append(f"| {case.id} | {case.trap} | {' | '.join(cells)} |")
    return "\n".join(lines) + "\n"


def benchmark_problems(outcomes: list[Outcome]) -> list[str]:
    """With recorded answers, attempt 1 must fail when it is executed and attempt 2 must pass."""
    problems = []
    for outcome in outcomes:
        name = f"{outcome.case} ({outcome.setup})"
        if (outcome.status, outcome.attempts) != ("passed", 2):
            detail = outcome.failures[-1]["failure"] if outcome.failures else ""
            problems.append(f"{name}: {outcome.status} after {outcome.attempts} attempts. {detail}".strip())
        elif outcome.failures[0]["level"] not in ("behavior", "executed"):
            problems.append(f"{name}: the wrong answer was rejected before it was executed")
    return problems


async def evaluate(
    *, cases_dir: Path, notes: Path, out: Path, model: str, sandbox: str, max_attempts: int, repeats: int,
    only: str = "", parallel: int = 4,
) -> tuple[list[Outcome], dict[str, bool], Path]:  # fmt: skip
    cases = load_cases(cases_dir, only)
    if not cases:
        raise ValueError(f"No evaluation cases match in {cases_dir}")
    limit = asyncio.Semaphore(parallel)
    async with Toolbox(sandbox) as tools:
        environment = await tools.call("sandbox", "check_environment")
        for part in ("dotnet", "database"):
            if not environment[part]["ok"]:
                raise ToolError(f"The evaluation needs a working sandbox. {environment[part]['details'][0]}")
        units = await load_units(cases, tools)
        hits = retrieval(cases, units, notes)

        async def one(case: Case, setup: str, repeat: int) -> Outcome:
            async with limit:
                outcome = await run_case(case, units[case.id], setup, repeat, model, tools, notes, max_attempts)
            print(f"  {outcome.status:<12} {case.id} ({setup}, attempts: {outcome.attempts})", flush=True)
            return outcome

        jobs = [one(case, setup, repeat) for repeat in range(repeats) for case in cases for setup in SETUPS]
        outcomes = await asyncio.gather(*jobs)

    folder = out / datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True)
    (folder / "results.md").write_text(render(model, max_attempts, cases, outcomes, hits), "utf-8")
    details = {"model": model, "retrieval": hits, "outcomes": [asdict(outcome) for outcome in outcomes]}
    (folder / "results.json").write_text(json.dumps(details, indent=2), "utf-8")
    return outcomes, hits, folder / "results.md"
