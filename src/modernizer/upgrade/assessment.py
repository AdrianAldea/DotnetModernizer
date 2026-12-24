"""The first step of an upgrade: reads a solution and plans everything that needs no model."""

import asyncio
import json
import re
from datetime import date
from pathlib import PurePosixPath

from pydantic import BaseModel

from ..tools import Toolbox
from . import frameworks, legacy, rules
from .legacy import Lookup
from .scan import scan
from .workspace import Snapshot, Workspace

CONFIG = "upgrade.json"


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


async def assess(
    workspace: Workspace, tools: Toolbox, *, target: int, extra_checks: list[Check], lookup: Lookup
) -> dict:
    """Return the plan that the user approves. It is stored in the checkpoints, so it is plain data."""
    paths = workspace.paths()
    config = Config.model_validate(json.loads(workspace.read(CONFIG))) if CONFIG in paths else Config()
    texts = {path: workspace.read(path) for path in paths if rules.is_relevant(path)}
    spelling = rules.correct_spelling(texts, paths)
    texts |= spelling
    if outside := rules.outside_references(texts):
        raise ValueError(f"Choose a parent folder that contains all projects: {'; '.join(outside[:3])}")

    versions = rules.source_versions(texts)
    old = sorted({version for found in versions.values() for version in found if version < target})
    conversion = legacy.Plan()
    if legacy.legacy_projects(texts):
        conversion = await legacy.plan(texts, paths, workspace.read, target, lookup)
        if not conversion.projects and not old:
            raise ValueError(_nothing_to_convert(conversion))
    if conversion.projects:
        old = [frameworks.FRAMEWORK, *old]
    elif not old:
        raise ValueError(_nothing_to_upgrade(texts, target))
    # The SDK of the newest version can also build the older ones.
    source = frameworks.FRAMEWORK if conversion.projects else old[-1]
    images = [frameworks.image_of(source), frameworks.image_of(target)]
    missing = await tools.call("sandbox", "check_sdks", versions=images)
    if missing["missing"]:
        raise ValueError("Get the missing images first:\n  " + "\n  ".join(missing["missing"]))

    edits = _apply_rules(texts, spelling, conversion, old[0], target)
    after = {path: text for path, text in {**texts, **edits.files}.items() if text is not None}
    packages = await _package_updates(after, edits, target, lookup)
    staying = {path for path in legacy.legacy_projects(texts) if path not in conversion.projects}
    moving = [path for path in paths if rules.is_project(path) and path not in staying]
    tests = list(dict.fromkeys([*conversion.tests, *(path for path in moving if _is_test(texts[path]))]))
    programs = _programs([*config.checks, *extra_checks], moving, after, tests)
    for program in programs:
        if program["expected"]:
            program["recorded"] = workspace.read(program["expected"]).splitlines()
    _note_version_checks(workspace, paths, target, edits)
    return {
        "source": source,
        "oldest": old[0],
        "target": target,
        "projects": versions,
        # Solutions of .NET Framework often contain projects that `dotnet build` cannot read.
        "targets": moving if conversion.projects or staying else find_targets(paths, config),
        "tests": tests,
        "programs": programs,
        "baseline_files": spelling | conversion.baseline,
        "files": edits.files,
        "changes": edits.changes,
        "manual": edits.manual,
        "packages": packages,
        "findings": await scan(Snapshot(workspace), tools, old[0], target),
        "warning": frameworks.support_warning(target, date.today()),
    }


def _apply_rules(
    texts: dict[str, str], spelling: dict[str, str], conversion: legacy.Plan, oldest: float, target: int
) -> rules.Edits:
    """Everything that is changed before the first build, in the order in which it is shown to the user."""
    planned = {path: text for path, text in {**texts, **conversion.target}.items() if text is not None}
    edits = rules.apply(planned, oldest, target)
    edits.files = spelling | conversion.target | edits.files
    spelled = [{"file": path, "text": "Names of files are written like the files themselves"} for path in spelling]
    edits.changes = spelled + conversion.changes + edits.changes
    edits.manual = conversion.manual + edits.manual
    return edits


async def _package_updates(texts: dict[str, str], edits: rules.Edits, target: int, lookup: Lookup) -> dict[str, dict]:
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


def _note_version_checks(workspace: Workspace, paths: list[str], target: int, edits: rules.Edits) -> None:
    """`#if NET6_0` stops being true after the upgrade, and the code inside disappears without a message."""
    for path in paths:
        if path.endswith(".cs"):
            for number, line in enumerate(workspace.read(path).split("\n"), 1):
                if rules.is_exact_version_check(line, target):
                    edits.note(path, f"Line {number}: `{line.strip()}` is false for {frameworks.label(target)}.")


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
    projects = [path for path in paths if rules.is_project(path)]
    if not projects:
        raise ValueError("No solution or project file found")
    return projects


def _nothing_to_convert(conversion: legacy.Plan) -> str:
    reasons = [f"  {item['file']}: {item['text']}" for item in conversion.manual]
    return "\n".join(["No project of this solution can be converted.", *reasons])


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


def _programs(checks: list[Check], projects: list[str], texts: dict[str, str], tests: list[str]) -> list[dict]:
    """The configured checks, and every other program that can be started without knowing anything about it."""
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
