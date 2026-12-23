"""The upgrade workflow.

    assess -> approve (human) -> baseline -> update -> verify <-> fix -> finish

Only `fix` uses a model. `verify` compares the new version with what the old version really did.
"""

import asyncio
import json
import operator
import re
import tempfile
from collections.abc import Awaitable, Callable
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, RetryPolicy, interrupt
from pydantic import BaseModel

from ..knowledge import KnowledgeBase
from ..policy import redact
from ..tools import Toolbox, ToolError
from . import frameworks, legacy, nuget, rules
from .compare import blocking, expectations, find_problems, is_better
from .fixer import Fixer, LazyFixer, guard
from .workspace import SOURCE_SUFFIXES, Workspace

CONFIG = "upgrade.json"
__all__ = ["Check", "Config", "LazyFixer", "build_graph"]
SHOWN_CHARACTERS = 120_000
MAX_READS = 3
_API_RETRY = RetryPolicy(max_attempts=4, initial_interval=2.0)

Lookup = Callable[[str], Awaitable[list[str] | None]]


class Check(BaseModel):
    """A program whose output must stay the same. With `requests` it is a web app that gets called."""

    project: str
    args: list[str] = []
    requests: list[dict] = []
    expected: str = ""  # a file with the output of the old version, recorded where that version still runs
    auto: bool = False


class Config(BaseModel):
    """The optional upgrade.json in the solution folder."""

    solution: str = ""
    checks: list[Check] = []


def _add_tokens(left: dict, right: dict) -> dict:
    return {key: left.get(key, 0) + right.get(key, 0) for key in left | right}


class State(TypedDict, total=False):
    assessment: dict
    approved: bool
    baseline: dict
    files: dict[str, str | None]  # changed files with their full text, or None for deleted ones
    restore: bool
    built: bool
    problems: list[dict]
    best: dict  # {"files", "problems", "built"}: where the next attempt starts
    attempt: int
    history: Annotated[list[dict], operator.add]
    review: Annotated[list[dict], operator.add]
    usage: Annotated[dict[str, int], _add_tokens]
    remaining: list[dict]
    outcome: str  # upgraded, incomplete or baseline_failed


def find_targets(paths: list[str], config: Config) -> list[str]:
    """What to build: the configured solution, the only solution, or every project."""
    if config.solution:
        if config.solution not in paths:
            raise ValueError(f"The solution {config.solution} from {CONFIG} does not exist")
        return [config.solution]
    solutions = [path for path in paths if path.lower().endswith((".sln", ".slnx"))]
    if solutions:
        depth = min(path.count("/") for path in solutions)
        top = [path for path in solutions if path.count("/") == depth]
        stems = {PurePosixPath(path).stem for path in top}
        if len(stems) > 1:
            raise ValueError(
                f'Several solutions found: {", ".join(top)}. Choose one in {CONFIG}: {{"solution": "..."}}'
            )
        return [min(top, key=lambda path: path.endswith(".slnx"))]  # old SDKs cannot read .slnx
    projects = [path for path in paths if _is_project(path)]
    if not projects:
        raise ValueError("No solution or project file found")
    return projects


def frameworks_to_run(projects: list[str], texts: dict[str, str], version: float) -> dict[str, str]:
    """The target framework of `version` for each project that has several, because `dotnet run` needs to know."""
    chosen = {}
    for project in projects:
        names = legacy.framework_of(_project_file(project, texts), texts).replace(" ", "").split(";")
        fitting = [name for name in names if frameworks.is_moniker_of(name, version)]
        if len(names) > 1 and fitting:
            chosen[project] = fitting[0]
    return chosen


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
    def announce(step: str, attempt: int = 0) -> None:
        get_stream_writer()({"step": step, "attempt": attempt})

    def current(workspace: Workspace, files: dict[str, str]) -> Callable[[str], str]:
        return lambda path: files[path] if path in files else workspace.read(path)

    async def run_version(workspace: Workspace, version: float, files: dict, assessment: dict, **options) -> dict:
        with tempfile.TemporaryDirectory(dir=workspace.folder) as folder:
            copy = workspace.materialize(Path(folder) / "solution", files)
            return await tools.call(
                "sandbox",
                "run_solution",
                workspace=str(copy),
                version=image_of(version),
                targets=assessment["targets"],
                tests=assessment["tests"],
                **options,
            )

    def image_of(version: float) -> str:
        if version == frameworks.FRAMEWORK:
            return "framework"
        return frameworks.sdk_tag(frameworks.runs_on(version))

    def run_frameworks(workspace: Workspace, files: dict, assessment: dict, version: float) -> dict[str, str]:
        read = current(workspace, files)
        texts = {path: read(path) for path in _existing(workspace, files) if rules.is_relevant(path)}
        projects = [*assessment["tests"], *(program["project"] for program in assessment["programs"])]
        return frameworks_to_run(projects, texts, version)

    async def scan(workspace: Workspace, files: dict[str, str], source: float) -> list[dict]:
        """Find code that behaves differently somewhere between the two versions."""
        read = current(workspace, files)
        existing = _existing(workspace, files)
        code = {path: read(path) for path in sorted(existing) if path.endswith(".cs")}
        groups = _compiled_together({path: read(path) for path in existing if _is_project(path)}, list(code))
        try:
            found = await tools.call("analysis", "find_breaking_changes", files=code, groups=groups)
        except ToolError as error:  # the comparison still works without the scan
            message = f"The scan for known breaking changes failed: {str(error)[:300]}"
            get_stream_writer()({"warning": message})
            return [{"id": "scan-failed", "since": target, "description": message, "file": "", "line": 0}]
        return [item for item in found["found"] if source < item["since"] <= target]

    async def assess(state: State) -> dict:
        announce("assessing")
        workspace = workspace_of()
        paths = workspace.paths()
        config = Config()
        if CONFIG in paths:
            config = Config.model_validate(json.loads(workspace.read(CONFIG)))
        texts = {path: workspace.read(path) for path in paths if rules.is_relevant(path)}
        spelling = rules.correct_spelling(texts, paths)
        texts |= spelling
        if outside := rules.outside_references(texts):
            raise ValueError(f"Choose a parent folder that contains all projects: {'; '.join(outside[:3])}")
        versions = rules.source_versions(texts)
        old = sorted({version for found in versions.values() for version in found if version < target})
        plan = legacy.Plan()
        if legacy.legacy_projects(texts):
            plan = await legacy.plan(texts, paths, workspace.read, target, lookup)
            if not plan.projects and not old:
                raise ValueError(
                    "No project of this solution can be converted.\n"
                    + "\n".join(f"  {item['file']}: {item['text']}" for item in plan.manual)
                )
        if plan.projects:
            old = [frameworks.FRAMEWORK, *old]
        elif not old:
            raise ValueError(_nothing_to_upgrade(texts, target))
        # The SDK of the newest version can also build the older ones.
        source = frameworks.FRAMEWORK if plan.projects else old[-1]
        missing = await tools.call("sandbox", "check_sdks", versions=[image_of(source), image_of(target)])
        if missing["missing"]:
            raise ValueError("Get the missing images first:\n  " + "\n  ".join(missing["missing"]))

        planned = {path: text for path, text in {**texts, **plan.target}.items() if text is not None}
        edits = rules.apply(planned, old[0], target)
        edits.files = spelling | plan.target | edits.files
        spelled = [{"file": path, "text": "Names of files are written like the files themselves"} for path in spelling]
        edits.changes = spelled + plan.changes + edits.changes
        edits.manual = plan.manual + edits.manual
        after = {path: text for path, text in {**texts, **edits.files}.items() if text is not None}
        updates = await package_updates(after, edits)
        projects = [path for path in paths if _is_project(path)]
        staying = {path for path in legacy.legacy_projects(texts) if path not in plan.projects}
        tests = [*plan.tests, *(path for path in projects if path not in staying and _is_test(texts[path]))]
        tests = list(dict.fromkeys(tests))
        programs = _programs(
            config, extra_checks or [], [path for path in projects if path not in staying], after, tests
        )
        for program in programs:
            if program["expected"]:
                program["recorded"] = workspace.read(program["expected"]).splitlines()
        # `#if NET6_0` stops being true after the upgrade, and the code inside disappears without a message.
        for path in paths:
            if path.endswith(".cs"):
                for number, line in enumerate(workspace.read(path).split("\n"), 1):
                    if rules.is_exact_version_check(line, target):
                        edits.note(path, f"Line {number}: `{line.strip()}` is false for {frameworks.label(target)}.")
        return {
            "assessment": {
                "source": source,
                "oldest": old[0],
                "target": target,
                "projects": versions,
                # Solutions of .NET Framework often contain projects that `dotnet build` cannot read.
                "targets": [path for path in projects if path not in staying]
                if plan.projects or staying
                else find_targets(paths, config),
                "tests": tests,
                "programs": programs,
                "baseline_files": spelling | plan.baseline,
                "files": edits.files,
                "changes": edits.changes,
                "manual": edits.manual,
                "packages": updates,
                "findings": await scan(workspace, {}, old[0]),
                "warning": frameworks.support_warning(target, date.today()),
            },
            "attempt": 0,
        }

    async def package_updates(texts: dict[str, str], edits: rules.Edits) -> dict[str, dict]:
        """Packages that follow the .NET version, with the newest version for the target."""
        followers = {item.id: item for item in rules.packages(texts) if rules.follows_framework(item, target)}
        answers = await asyncio.gather(*(lookup(name) for name in followers))
        updates, unreachable = {}, []
        for package, available in zip(followers.values(), answers, strict=True):
            if available is None:
                unreachable.append(package.id)
            elif version := rules.newest(available, target):
                updates[package.id] = {"from": package.version, "to": version}
        if unreachable:
            text = f"NuGet could not be reached, so these packages keep their version: {', '.join(unreachable)}"
            edits.note("NuGet", text)
        return updates

    async def approve(state: State) -> Command[Literal["baseline", "__end__"]]:
        approved = interrupt({"question": "Approve this upgrade?", "assessment": state["assessment"]}) is True
        return Command(update={"approved": approved}, goto="baseline" if approved else END)

    async def baseline(state: State) -> Command[Literal["update", "__end__"]]:
        announce("baseline")
        assessment, workspace = state["assessment"], workspace_of()
        source, files = assessment["source"], assessment["baseline_files"]
        read = current(workspace, files)
        texts = {path: read(path) for path in _existing(workspace, files) if rules.is_relevant(path)}

        def is_runnable(program: dict) -> bool:
            """In a mixed solution, Mono can only run the programs of .NET Framework."""
            framework = legacy.framework_of(_project_file(program["project"], texts), texts)
            return source != frameworks.FRAMEWORK or bool(frameworks.LEGACY_MONIKER.search(framework))

        chosen = run_frameworks(workspace, files, assessment, source)
        programs = [
            program | {"skip": program.get("recorded") is not None or not is_runnable(program)}
            for program in assessment["programs"]
        ]
        runs_on = frameworks.runs_on(source)
        is_mixed = frameworks.FRAMEWORK < assessment["oldest"] < source
        options = {"programs": programs, "frameworks": chosen, "rounds": 2}
        options["roll_forward"] = runs_on != source or is_mixed
        options["keep_going"] = source == frameworks.FRAMEWORK  # some projects may only build on Windows
        result = await run_version(workspace, source, files, assessment, **options)
        problems = [] if result["built"] else find_problems(result, {}, source)
        if problems and source != frameworks.FRAMEWORK:
            return Command(update={"outcome": "baseline_failed", "problems": problems, "files": {}}, goto=END)
        expected = expectations(result | {"stand_in": runs_on != source}, programs, source)
        expected["note"] = _baseline_note(source, problems, is_mixed)
        return Command(update={"baseline": expected}, goto="update")

    async def update(state: State) -> dict:
        workspace, assessment = workspace_of(), state["assessment"]
        files = dict(assessment["files"])
        read = current(workspace, files)
        texts = {path: read(path) for path in _existing(workspace, files) if rules.is_relevant(path)}
        wanted = {name: change["to"] for name, change in assessment["packages"].items()}
        return {"files": files | rules.set_versions(texts, wanted), "restore": True}

    async def verify(state: State) -> Command[Literal["fix", "finish"]]:
        attempt = state["attempt"]
        announce("verifying", attempt)
        workspace, assessment = workspace_of(), state["assessment"]
        known = state["baseline"]["outputs"]
        programs = [program | {"skip": str(index) not in known} for index, program in enumerate(assessment["programs"])]
        chosen = run_frameworks(workspace, state["files"], assessment, target)
        result = await run_version(
            workspace,
            target,
            state["files"],
            assessment,
            programs=programs,
            frameworks=chosen,
            restore=state["restore"],
        )
        problems, built = find_problems(result, state["baseline"], target), result["built"]
        best = state.get("best")
        new = {"files": state["files"], "problems": problems, "built": built}
        change = {"best": new, "problems": problems, "built": built, "restore": False}
        if best and not is_better(problems, built, best["problems"], best["built"]):
            entry = {"attempt": attempt, "event": "undone", "problems": problems}
            projects_changed = _project_files(best["files"]) != _project_files(state["files"])
            change = {"files": best["files"], "problems": best["problems"], "built": best["built"]}
            change |= {"history": [entry], "restore": projects_changed}
            problems = best["problems"]
        elif attempt:
            change["history"] = [{"attempt": attempt, "event": "kept", "problems": problems}]
        can_continue = problems and fixer and attempt < max_attempts
        return Command(update=change, goto="fix" if can_continue else "finish")

    async def fix(state: State) -> Command[Literal["fix", "verify", "finish"]]:
        attempt, workspace, files = state["attempt"] + 1, workspace_of(), state["files"]
        announce("fixing", attempt)
        assessment, read = state["assessment"], current(workspace, files)
        known = _existing(workspace, files)
        shown = _files_to_show(state["problems"], assessment["findings"], known)
        usage, reads = {}, 0
        while True:
            request = {
                "upgrade": rules.describe_path(assessment["source"], target),
                "attempt": attempt,
                "problems": state["problems"][:30],
                "known_breaking_changes_in_this_code": assessment["findings"][:50],
                "notes": _notes(knowledge, state["problems"], assessment["findings"], assessment["oldest"]),
                "files": _shown(shown, read),
                "other_files": [path for path in sorted(known) if PurePosixPath(path).suffix in SOURCE_SUFFIXES][:500],
                "packages": sorted({f"{item.id} {item.version}" for item in rules.packages(_relevant(known, read))}),
                "history": [entry for entry in state.get("history", []) if entry["attempt"] > 0],
            }
            proposal, used = await fixer.propose(request, assessment["source"])
            usage = _add_tokens(usage, used.model_dump())
            wanted = [path for path in proposal.read if path in known and path not in shown]
            if proposal.edits or proposal.packages or not wanted or reads == MAX_READS:
                break
            shown, reads = [*wanted, *shown], reads + 1

        tests = {path.rpartition("/")[0] + "/" for path in assessment["tests"]}
        test_files = {path for path in known if any(path.startswith(folder) for folder in tests)}
        broken = {item["file"] for item in state["problems"] if item["kind"] == "error"}
        applied = guard(proposal, read, known, test_files, broken)
        package_files = await _package_files(proposal, known, read, applied.rejected)
        changed = {} if applied.rejected else applied.files | package_files
        entry = {
            "attempt": attempt,
            "event": "rejected" if applied.rejected else "proposed",
            "explanation": proposal.explanation,
            "edited": sorted(changed),
            "reasons": applied.rejected or ([] if changed else ["The proposal contains no change"]),
        }
        update = {"attempt": attempt, "history": [entry], "usage": usage}
        if not changed:
            return Command(update=update, goto="fix" if attempt < max_attempts else "finish")
        update |= {
            "files": files | changed,
            "review": applied.review + _new_packages(package_files, read),
            "restore": bool(package_files) or state["restore"],
        }
        return Command(update=update, goto="verify")

    async def _package_files(proposal, known: set[str], read, rejected: list[str]) -> dict[str, str]:
        texts = _relevant(known, read)
        used = {package.id.lower() for package in rules.packages(texts)}
        wanted = {}
        added = {}
        for change in proposal.packages:
            # Both end up in a project file, where other text could become a command.
            if not re.fullmatch(r"[\w.\-]+", change.id) or not re.fullmatch(
                r"\d+(\.\d+){1,3}(-[\w.\-]+)?", change.version
            ):
                rejected.append(f"{change.id}: Not a valid package name and version")
                continue
            is_new = change.id.lower() not in used
            if is_new and (reason := _why_not_add(change, known)):
                rejected.append(f"{change.id}: {reason}")
                continue
            available = await lookup(change.id)
            if available is not None and change.version not in available:
                rejected.append(f"{change.id}: Version {change.version} does not exist")
            elif is_new:
                added |= rules.add_packages(texts | added, change.project, {change.id: change.version})
            else:
                wanted[change.id] = change.version
        return added | rules.set_versions(texts | added, wanted)

    async def finish(state: State) -> dict:
        announce("finishing", state["attempt"])
        for entry in state.get("history", []):
            kept = any(
                other["attempt"] == entry["attempt"] and other["event"] == "kept" for other in state.get("history", [])
            )
            if entry["event"] == "proposed" and kept and not blocking(state["problems"]):
                path = rules.describe_path(state["assessment"]["source"], target)
                knowledge.remember(path, entry["explanation"])
        return {
            "outcome": "upgraded" if state["built"] and not blocking(state["problems"]) else "incomplete",
            "remaining": await scan(workspace_of(), state["files"], state["assessment"]["oldest"]),
        }

    graph = StateGraph(State)
    graph.add_node("assess", assess)
    graph.add_node("approve", approve)
    graph.add_node("baseline", baseline)
    graph.add_node("update", update)
    graph.add_node("verify", verify)
    graph.add_node("fix", fix, retry_policy=_API_RETRY)
    graph.add_node("finish", finish)
    graph.add_edge(START, "assess")
    graph.add_edge("assess", "approve")
    graph.add_edge("update", "verify")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)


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


def _existing(workspace: Workspace, files: dict[str, str | None]) -> set[str]:
    return {path for path in {*workspace.paths(), *files} if files.get(path, "") is not None}


def _compiled_together(projects: dict[str, str], code: list[str]) -> list[dict[str, list[str]]]:
    """For every project its own files, and as context those of the projects it uses."""
    folders = {path.rpartition("/")[0]: path for path in projects}
    own = {path: [] for path in ["", *projects]}
    for file in code:
        folder = file.rpartition("/")[0]
        while folder and folder not in folders:
            folder = folder.rpartition("/")[0]
        own[folders.get(folder, "")].append(file)
    groups = [{"files": own[""], "context": []}]
    references = legacy.references_of(projects)
    for path in projects:
        used = sorted(legacy.reachable([path], references) - {path})
        groups.append({"files": own[path], "context": [file for item in used for file in own.get(item, [])]})
    return [group for group in groups if group["files"]]


def _project_file(project: str, texts: dict[str, str]) -> str:
    """A check may name the project file or its folder."""
    inside = (path for path in texts if path.rpartition("/")[0] == project and _is_project(path))
    return project if project in texts else next(inside, project)


def _is_project(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in rules.PROJECT_SUFFIXES


def _nothing_to_upgrade(texts: dict[str, str], target: int) -> str:
    text = "\n".join(texts.values())
    if any(PurePosixPath(path).name == "project.json" for path in texts) and '"frameworks"' in text:
        return (
            "This solution uses project.json, an early format. Open it in Visual Studio 2017 first, which converts it."
        )
    if "netstandard" in text:
        return "Nothing to upgrade: libraries for .NET Standard work with every version of .NET"
    return f"Nothing to upgrade: no project targets a version older than {frameworks.label(target)}"


def _is_test(text: str) -> bool:
    return "Microsoft.NET.Test.Sdk" in text or "<IsTestProject>true" in text


def _programs(config: Config, extra: list[Check], projects: list[str], texts: dict[str, str], tests: list[str]) -> list:
    """The configured checks, and every other program that can be started without knowing anything about it."""
    checks = [*config.checks, *extra]
    result, configured = [], set()
    for check in checks:
        matches = [path for path in projects if path == check.project or path.rpartition("/")[0] == check.project]
        if not matches:
            raise ValueError(f"The check names a project that does not exist: {check.project}")
        configured.add(matches[0])
        result.append(check)
    for path in projects:
        if path in configured or path in tests or legacy.framework_of(path, texts).endswith("-windows"):
            continue
        if "Microsoft.NET.Sdk.Web" in texts[path]:
            result.append(Check(project=path, requests=[{"path": "/"}], auto=True))
        elif re.search(r"<OutputType>\s*Exe\s*<", texts[path], re.IGNORECASE):
            result.append(Check(project=path, auto=True))
    return [check.model_dump() for check in result]


def _new_packages(files: dict[str, str], read: Callable[[str], str]) -> list[dict]:
    notes = []
    for path, text in files.items():
        before = {package.id for package in rules.packages({path: read(path)})}
        names = [package.id for package in rules.packages({path: text}) if package.id not in before]
        notes += [{"file": path, "text": f"The AI added the package {name}."} for name in names]
    return notes


def _why_not_add(change, known: set[str]) -> str:
    """Names from a model can be wrong, and anyone can publish a package under a wrong name.

    NuGet reserves these prefixes for Microsoft.
    """
    if not change.id.startswith(("Microsoft.", "System.")):
        return "The solution does not use this package. Only packages from Microsoft can be added"
    if change.project not in known or not _is_project(change.project):
        return "`project` must be the project file that needs this package"
    return ""


def _project_files(files: dict[str, str]) -> dict[str, str]:
    return {path: text for path, text in files.items() if rules.is_relevant(path)}


def _relevant(known: set[str], read: Callable[[str], str]) -> dict[str, str]:
    return {path: read(path) for path in known if PurePosixPath(path).suffix.lower() in rules.MSBUILD_SUFFIXES}


def _files_to_show(problems: list[dict], findings: list[dict], known: set[str]) -> list[str]:
    """Files with errors first. Changed behavior has no location, so the suspects are shown for it."""
    paths = [item["file"] for item in problems]
    if any(item["kind"] == "behavior" for item in problems):
        paths += [item["file"] for item in findings]
        # A stack trace names the file that failed.
        text = "\n".join(item["message"] for item in problems)
        paths += [path for path in sorted(known) if path.endswith(".cs") and f"/{path}:line" in text]
    return [path for path in dict.fromkeys(paths) if path in known]


def _shown(paths: list[str], read: Callable[[str], str]) -> dict[str, str]:
    shown, size = {}, 0
    for path in paths:
        text = redact(read(path))
        size += len(text)
        if size > SHOWN_CHARACTERS and shown:
            break
        shown[path] = text
    return shown


def _notes(
    knowledge: KnowledgeBase, problems: list[dict], findings: list[dict], source: float, limit: int = 8
) -> list[dict]:
    """Notes that name a finding or an error code, then the best matches for the remaining text."""
    codes = {item["code"] for item in problems if item["code"]}
    exact = knowledge.named({item["id"] for item in findings}) + knowledge.mentioning(codes)
    query = " ".join([*(item["message"][:500] for item in problems[:10]), *codes])
    similar = [note for note in knowledge.search(query, 3 * limit) if _is_about(note.text, source)]
    notes = {note.source: note.text for note in [*exact, *similar]}
    return [{"source": source, "text": text} for source, text in list(notes.items())[:limit]]


def _is_about(note: str, source: float) -> bool:
    """Changes that the old version already had are not news. Lessons from earlier runs name no version."""
    since = re.match(r"since: ([\d.]+)", note)
    return since is None or float(since[1]) > source
