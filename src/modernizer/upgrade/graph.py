"""The upgrade workflow.

    assess -> approve (human) -> baseline -> update -> verify <-> fix -> finish

After that, a person can write to the model. Then the graph starts again at `fix`, from the current files.
Only `fix` uses a model. `verify` compares the new version with what the old version really did.
"""

import operator
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, RetryPolicy, interrupt

from ..knowledge import KnowledgeBase
from ..tools import Toolbox, ToolError
from . import clashes, conversation, edges, frameworks, legacy, nuget, rules
from .assessment import Check, assess
from .compare import (
    added_lines,
    blocking,
    expectations,
    find_problems,
    is_better,
    is_same,
    may_try_again,
    next_to_solve,
    only_trades_errors,
    without_errors,
)
from .fixer import Fixer, Proposal, UnusableAnswer, guard
from .legacy import Lookup
from .repair import add_usage, ask_for_fix, change_packages, new_packages, repeated, with_code
from .scan import scan
from .workspace import Snapshot, Workspace

_MAX_CLASH_ROUNDS = 5
_API_RETRY = RetryPolicy(max_attempts=4, initial_interval=2.0)


class State(TypedDict, total=False):
    assessment: dict
    approved: bool
    baseline: dict
    files: dict[str, str | None]  # changed files with their full text, or None for deleted ones
    restore: bool
    built: bool
    problems: list[dict]
    edges: dict  # what `edges.probe` compared: {"methods", "cases", "left_out"}
    rewritten: list[dict]  # notes about code that rules changed because of a build error
    best: dict  # {"files", "problems", "built", "edges", "rewritten"}: where the next attempt starts
    attempt: int
    limit: int  # the last attempt that a message allows. Missing before the first message
    history: Annotated[list[dict], operator.add]
    review: Annotated[list[dict], operator.add]  # of the changes that were kept
    unconfirmed: list[dict]  # the review notes of the change that is being verified
    usage: Annotated[dict[str, float], add_usage]
    remaining: list[dict]
    outcome: str  # upgraded, incomplete or baseline_failed


def frameworks_to_run(projects: list[str], texts: dict[str, str], version: float) -> dict[str, str]:
    """The target framework of `version` for each project that has several, because `dotnet run` needs to know."""
    chosen = {}
    for project in projects:
        names = legacy.framework_of(_project_file(project, texts), texts).replace(" ", "").split(";")
        fitting = [name for name in names if frameworks.is_moniker_of(name, version)]
        if len(names) > 1 and fitting:
            chosen[project] = fitting[0]
    return chosen


class _Steps:
    """The nodes of the graph. LangGraph calls them with the state and merges what they return into it."""

    def __init__(
        self,
        workspace_of: Callable[[], Workspace],
        tools: Toolbox,
        fixer: Fixer | None,
        knowledge: KnowledgeBase,
        *,
        target: int,
        extra_checks: list[Check],
        max_attempts: int,
        lookup: Lookup,
    ) -> None:
        self._workspace_of, self._tools, self._fixer, self._knowledge = workspace_of, tools, fixer, knowledge
        self._target, self._extra_checks, self._max_attempts = target, extra_checks, max_attempts
        self._lookup = lookup

    async def assess(self, state: State) -> dict:
        _announce("assessing")
        assessment = await assess(
            self._workspace_of(), self._tools, target=self._target, extra_checks=self._extra_checks, lookup=self._lookup
        )
        return {"assessment": assessment, "attempt": 0}

    async def approve(self, state: State) -> Command[Literal["baseline", "__end__"]]:
        approved = interrupt({"question": "Approve this upgrade?", "assessment": state["assessment"]}) is True
        return Command(update={"approved": approved}, goto="baseline" if approved else END)

    async def baseline(self, state: State) -> Command[Literal["update", "__end__"]]:
        _announce("baseline")
        assessment = state["assessment"]
        source, snapshot = assessment["source"], Snapshot(self._workspace_of(), assessment["baseline_files"])
        texts = snapshot.texts(rules.is_relevant)

        def is_runnable(program: dict) -> bool:
            """In a mixed solution, Mono can only run the programs of .NET Framework."""
            framework = legacy.framework_of(_project_file(program["project"], texts), texts)
            return source != frameworks.FRAMEWORK or bool(frameworks.LEGACY_MONIKER.search(framework))

        programs = [
            program | {"skip": program.get("recorded") is not None or not is_runnable(program)}
            for program in assessment["programs"]
        ]
        has_stand_in = frameworks.runs_on(source) != source
        is_mixed = frameworks.FRAMEWORK < assessment["oldest"] < source
        result = await self._run(
            snapshot,
            source,
            assessment,
            programs,
            rounds=2,
            roll_forward=has_stand_in or is_mixed,
            keep_going=source == frameworks.FRAMEWORK,  # some projects may only build on Windows
        )
        problems = [] if result["built"] else find_problems(result, {}, source)
        if problems and source != frameworks.FRAMEWORK:
            return Command(update={"outcome": "baseline_failed", "problems": problems, "files": {}}, goto=END)
        expected = expectations(result | {"stand_in": has_stand_in}, programs, source)
        expected["note"] = _baseline_note(source, problems, is_mixed)
        return Command(update={"baseline": expected}, goto="update")

    async def update(self, state: State) -> dict:
        assessment = state["assessment"]
        files = dict(assessment["files"])
        texts = Snapshot(self._workspace_of(), files).texts(rules.is_relevant)
        wanted = {name: change["to"] for name, change in assessment["packages"].items()}
        return {"files": files | rules.set_versions(texts, wanted), "restore": True}

    async def verify(self, state: State) -> Command[Literal["fix", "finish"]]:
        attempt, best = state["attempt"], state.get("best")
        _announce("verifying", attempt)
        current = await self._check(state, state["files"])
        failed, dropped = current["problems"], []
        tried = Snapshot(self._workspace_of(), state["files"])
        if best and not self._is_kept(state, current, best):
            known = Snapshot(self._workspace_of(), best["files"]).paths
            files, left_out = without_errors(best["files"], state["files"], failed, known)
            partial = await self._check(state, files) if left_out else best
            if self._improves(partial, best) and not self._improves(
                best, partial
            ):  # "as good as before" is not enough here
                current, dropped = partial, left_out
        is_undone = bool(best) and not self._is_kept(state, current, best)
        if is_undone:
            entry = {"attempt": attempt, "event": "undone", "problems": with_code(failed, tried)}
            projects_changed = _project_files(best["files"]) != _project_files(state["files"])
            change, current = {"history": [entry], "restore": projects_changed}, best
        else:
            change = {"best": current, "restore": False}
            if attempt:
                entry = {"attempt": attempt, "event": "kept", "problems": current["problems"]}
                change["history"] = [
                    entry | ({"dropped": dropped, "errors": with_code(failed, tried)} if dropped else {})
                ]
                change["review"] = [note for note in state.get("unconfirmed", []) if note["file"] not in dropped]
        can_continue = self._fixer and self._may_continue(state, current["problems"], attempt, is_undone)
        return Command(update=change | current, goto="fix" if can_continue else "finish")

    def _may_continue(self, state: State, problems: list[dict], attempt: int, has_failed: bool) -> bool:
        if not conversation.has_message(state.get("history", [])):
            return may_try_again(problems, attempt, self._max_attempts)
        # The person decides about everything that is not blocking, so the model does not go on with it alone.
        return attempt < state["limit"] and (has_failed or bool(blocking(problems)))

    def _is_kept(self, state: State, new: dict, old: dict) -> bool:
        """A person may also ask for other code with the same result. Then it does not have to improve anything."""
        if self._improves(new, old):
            return True
        if not conversation.has_message(state.get("history", [])) or not new["built"] or blocking(new["problems"]):
            return False
        return is_same(new["problems"], old["problems"])

    def _improves(self, new: dict, old: dict) -> bool:
        if not is_better(new["problems"], new["built"], old["problems"], old["built"]):
            return False
        if new["built"] or old["built"]:
            return True
        before, after = (Snapshot(self._workspace_of(), item["files"]) for item in (old, new))
        broken = {item["file"] for item in new["problems"]} & after.paths
        texts = {path: (before.read(path) if path in before.paths else "", after.read(path)) for path in broken}
        added = {path: added_lines(*pair) for path, pair in texts.items()}
        return not only_trades_errors(new["problems"], old["problems"], added)

    async def _check(self, state: State, files: dict[str, str | None]) -> dict:
        """Build and compare the new version. What code can solve alone is solved here and costs no attempt."""
        current = await self._build_and_compare(state, files, state.get("rewritten") or [])
        # A project is only compiled when those that it uses do, so more clashes can appear.
        for _ in range(_MAX_CLASH_ROUNDS):
            if current["built"]:
                break
            snapshot = Snapshot(self._workspace_of(), current["files"])
            try:
                changed, notes = await clashes.solve(current["problems"], snapshot, self._tools)
            except ToolError:  # then it stays a problem for the model
                break
            if not changed:
                break
            notes = current["rewritten"] + [note for note in notes if note not in current["rewritten"]]
            solved = await self._build_and_compare(state, current["files"] | changed, notes)
            if not self._improves(solved, current):
                break
            current = solved
        return current

    async def _build_and_compare(self, state: State, files: dict[str, str | None], rewritten: list[dict]) -> dict:
        assessment, known = state["assessment"], state["baseline"]["outputs"]
        programs = [program | {"skip": str(index) not in known} for index, program in enumerate(assessment["programs"])]
        snapshot = Snapshot(self._workspace_of(), files)
        result = await self._run(snapshot, self._target, assessment, programs, restore=state["restore"])
        problems, compared = find_problems(result, state["baseline"], self._target), {}
        if (state["attempt"] or rewritten) and not blocking(problems):
            compared = await self._check_edges(state, files)
            problems = compared.pop("problems") + problems
        built = result["built"]
        return {"files": files, "problems": problems, "built": built, "edges": compared, "rewritten": rewritten}

    async def _check_edges(self, state: State, files: dict[str, str | None]) -> dict:
        """Tests and output are right. Do the changed methods also give the old results for unusual values?"""
        _announce("probing", state["attempt"])
        assessment, workspace = state["assessment"], self._workspace_of()
        source = assessment["source"]
        old, new = Snapshot(workspace, assessment["baseline_files"]), Snapshot(workspace, files)
        before, after = edges.changed_code(old, new)
        if not before:
            return {"methods": 0, "cases": 0, "problems": [], "left_out": []}

        def runner(snapshot: Snapshot, version: float, **options) -> edges.Run:
            async def run(extra: dict[str, str], targets: list[str], programs: list[dict]) -> dict:
                changed = Snapshot(workspace, snapshot.changed | extra)
                plan = {"targets": targets, "tests": []}
                return await self._run(changed, version, plan, programs, keep_going=True, **options)

            return run

        roll_forward = frameworks.runs_on(source) != source
        try:
            found = await self._tools.call("analysis", "changed_methods", before=before, after=after)
            return await edges.probe(
                found["methods"],
                edges.Side(
                    source, old.texts(rules.is_relevant), runner(old, source, rounds=2, roll_forward=roll_forward)
                ),
                edges.Side(self._target, new.texts(rules.is_relevant), runner(new, self._target)),
            )
        except ToolError as error:  # the other results are still valid
            reason = f"Edge cases of the changed methods, because the check failed: {str(error)[:300]}"
            return {"methods": 0, "cases": 0, "problems": [], "left_out": [reason]}

    async def fix(self, state: State) -> Command[Literal["fix", "verify", "finish"]]:
        attempt, snapshot = state["attempt"] + 1, Snapshot(self._workspace_of(), state["files"])
        _announce("fixing", attempt)
        findings = await self._current_findings(state, snapshot)
        has_message = conversation.has_message(state.get("history", []))
        problems = next_to_solve(state["problems"], is_extra=not has_message and attempt > self._max_attempts)
        proposal, usage = await ask_for_fix(self._fixer, self._knowledge, snapshot, state, attempt, problems, findings)
        if has_message and _is_only_an_answer(proposal):
            entry = {"attempt": state["attempt"], "event": "answered", "explanation": proposal.explanation}
            return Command(update={"history": [entry], "usage": usage}, goto="finish")
        tests = {path.rpartition("/")[0] + "/" for path in state["assessment"]["tests"]}
        test_files = {path for path in snapshot.paths if any(path.startswith(folder) for folder in tests)}
        broken = {item["file"] for item in state["problems"] if item["kind"] == "error"}
        applied = guard(proposal, snapshot.read, snapshot.paths, test_files, broken)
        package_files, not_allowed = await change_packages(proposal, snapshot, self._lookup)
        same = repeated(proposal, state.get("history", []))
        rejected = applied.rejected or ([same] if same else [])
        skipped = applied.present + applied.skipped + not_allowed
        changed = {} if rejected else applied.files | package_files
        if not changed and not rejected:
            rejected, skipped = skipped, []
        entry = {
            "attempt": attempt,
            "event": "rejected" if rejected else "proposed",
            "explanation": proposal.explanation,
            "edited": sorted(changed),
            "edits": [edit.model_dump() for edit in proposal.edits],
            "packages": [package.model_dump() for package in proposal.packages],
            "reasons": rejected or ([] if changed else ["The proposal contains no change"]),
            "skipped": skipped,
            "repeated": bool(same or applied.present) and not changed,
        }
        update = {"attempt": attempt, "history": [entry], "usage": usage}
        if not changed:
            can_continue = self._may_continue(state, state["problems"], attempt, has_failed=True)
            return Command(update=update, goto="fix" if can_continue else "finish")
        update |= {
            "files": state["files"] | changed,
            "unconfirmed": applied.review + new_packages(package_files, snapshot.read),
            "restore": bool(package_files) or state["restore"],
        }
        return Command(update=update, goto="verify")

    async def _current_findings(self, state: State, snapshot: Snapshot) -> list[dict]:
        """The known breaking changes that are still in the code. A solved one would invite the same fix again."""
        assessment = state["assessment"]
        if not any(entry["event"] == "kept" for entry in state.get("history", [])):
            return assessment["findings"]
        found = await scan(snapshot, self._tools, assessment["oldest"], self._target)
        has_failed = any(item["id"] == "scan-failed" for item in found)
        return assessment["findings"] if has_failed else found

    async def finish(self, state: State) -> dict:
        _announce("finishing", state["attempt"])
        assessment, history = state["assessment"], state.get("history", [])
        is_solved = not blocking(state["problems"])
        if is_solved:
            # The explanation of a change that was used in part also describes the part that failed.
            partly = {entry["attempt"] for entry in history if entry.get("dropped") or entry.get("skipped")}
            kept = {entry["attempt"] for entry in history if entry["event"] == "kept"} - partly
            path = rules.describe_path(assessment["source"], self._target)
            doubtful = {item["file"] for item in state["problems"] if item["kind"] == "edge"}
            for entry in conversation.before_messages(history):  # later explanations are replies to a person
                is_right = entry["event"] == "proposed" and doubtful.isdisjoint(entry["edited"])
                if is_right and entry["attempt"] in kept:
                    self._knowledge.remember(path, entry["explanation"])
        snapshot = Snapshot(self._workspace_of(), state["files"])
        return {
            "outcome": "upgraded" if state["built"] and is_solved else "incomplete",
            "remaining": await scan(snapshot, self._tools, assessment["oldest"], self._target),
        }

    async def _run(self, snapshot: Snapshot, version: float, assessment: dict, programs: list[dict], **options) -> dict:
        """Build and run a copy of the solution on one version of .NET."""
        projects = [*assessment["tests"], *(program["project"] for program in programs)]
        chosen = frameworks_to_run(projects, snapshot.texts(rules.is_relevant), version)
        workspace = snapshot.workspace
        with tempfile.TemporaryDirectory(dir=workspace.folder) as folder:
            copy = workspace.materialize(Path(folder) / "solution", snapshot.changed)
            return await self._tools.call(
                "sandbox",
                "run_solution",
                workspace=str(copy),
                version=frameworks.image_of(version),
                targets=assessment["targets"],
                tests=assessment["tests"],
                programs=programs,
                frameworks=chosen,
                **options,
            )


def build_graph(
    workspace_of: Callable[[], Workspace],
    tools: Toolbox,
    fixer: Fixer | None,
    knowledge: KnowledgeBase,
    *,
    target: int,
    extra_checks: list[Check] | None = None,
    max_attempts: int = 5,
    lookup: Lookup = nuget.versions,
    checkpointer=None,
):
    steps = _Steps(
        workspace_of,
        tools,
        fixer,
        knowledge,
        target=target,
        extra_checks=extra_checks or [],
        max_attempts=max_attempts,
        lookup=lookup,
    )
    graph = StateGraph(State)
    graph.add_node("assess", steps.assess)
    graph.add_node("approve", steps.approve)
    graph.add_node("baseline", steps.baseline)
    graph.add_node("update", steps.update)
    graph.add_node("verify", steps.verify)
    graph.add_node("fix", steps.fix, retry_policy=_API_RETRY)
    graph.add_node("finish", steps.finish)
    graph.add_conditional_edges(START, _first_step, ["assess", "fix"])
    graph.add_edge("assess", "approve")
    graph.add_edge("update", "verify")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)


def _first_step(state: State) -> Literal["assess", "fix"]:
    """An upgrade that has an outcome only starts again because of a message."""
    return "fix" if state.get("outcome") else "assess"


def _is_only_an_answer(proposal: Proposal) -> bool:
    has_more = proposal.edits or proposal.packages or proposal.read
    return not has_more and not isinstance(proposal, UnusableAnswer)


def _announce(step: str, attempt: int = 0) -> None:
    get_stream_writer()({"step": step, "attempt": attempt})


def _baseline_note(source: float, problems: list[dict], is_mixed: bool) -> str:
    """How far the run of the old version can be trusted."""
    name, runs_on = frameworks.label(source), frameworks.runs_on(source)
    if problems:  # it may still build on Windows, so the upgrade goes on
        place = f"{problems[0]['file']}: " if problems[0]["file"] else ""
        return f"Not all of the old version builds on Linux. {place}{problems[0]['message'][:300]}"
    if runs_on != source:
        return (
            f"The old version ran on {frameworks.label(runs_on)}, because there is no image for {name}. "
            "What changed between these two is not compared."
        )
    if is_mixed:
        return f"Programs for versions before {name} ran on {name}."
    if source == frameworks.FRAMEWORK:
        return "The old version ran on Mono, which is close to .NET Framework but not the same."
    return ""


def _project_file(project: str, texts: dict[str, str]) -> str:
    """A check may name the project file or its folder."""
    inside = (path for path in texts if path.rpartition("/")[0] == project and rules.is_project(path))
    return project if project in texts else next(inside, project)


def _project_files(files: dict[str, str]) -> dict[str, str]:
    return {path: text for path, text in files.items() if rules.is_relevant(path)}
