"""Decides how one candidate is checked. The checks themselves run in the sandbox."""

import asyncio
from typing import NamedTuple

from pydantic import ValidationError

from .characterization import Cases, recorder, xunit_tests
from .policy import violations
from .project import BehaviorCheck, Project, ProjectError
from .tools import Toolbox


class Verdict(NamedTuple):
    ok: bool | None  # None when the check could not run
    level: str  # the evidence, see docs/architecture.md
    details: list[str]
    tests: str = ""  # the generated xUnit tests, when they decided the verdict


async def check(project: Project, tools: Toolbox, unit: dict, code: str, dependencies: list[dict]) -> Verdict:
    """`dependencies` are the accepted upstream files, in build order."""
    if problems := violations(unit["kind"], code):
        return Verdict(False, "policy", problems)
    if unit["kind"] == "sql":
        return await _check_sql(project, tools, unit, code, dependencies)
    return await _check_csharp(project, tools, unit, code, dependencies)


async def _check_sql(project: Project, tools: Toolbox, unit: dict, code: str, dependencies: list[dict]) -> Verdict:
    if unit["id"] not in project.sql_checks:
        return Verdict(None, "not executed", ["No SQL check is configured"])
    result = await tools.call(
        "sandbox",
        "validate_sql",
        setup=[item["code"] for item in dependencies],
        candidate=code,
        checks=project.read(project.sql_checks[unit["id"]]),
    )
    return Verdict(result["ok"], "not executed" if result["ok"] is None else "executed", result["details"])


async def _check_csharp(project: Project, tools: Toolbox, unit: dict, code: str, dependencies: list[dict]) -> Verdict:
    files = {item["target"]: item["code"] for item in dependencies} | {unit["target"]: code}
    build = tools.call("sandbox", "build_csharp", files=files)
    behavior = project.behavior_checks.get(unit["id"])
    if behavior is None:
        result = await build
        return Verdict(result["ok"], "compiled", result["details"])

    # Most candidates compile, so do not wait for the build. If it fails, the tests are ignored.
    built, tested = await asyncio.gather(build, _check_behavior(project, tools, unit, behavior, files))
    return tested if built["ok"] else Verdict(built["ok"], "compiled", built["details"])


async def _check_behavior(
    project: Project, tools: Toolbox, unit: dict, behavior: BehaviorCheck, files: dict[str, str]
) -> Verdict:
    """Record what the legacy code does, write tests that expect exactly that, and run them on the migrated code."""
    try:
        cases = Cases.model_validate_json(project.read(behavior.cases))
    except ValidationError as error:
        raise ProjectError(f"{behavior.cases} is not valid: {error}") from error
    legacy = {name: project.read(f"{project.csharp_dir}/{name}") for name in behavior.legacy_files}
    program = recorder(cases, behavior.legacy_namespaces)
    recorded = await tools.call("sandbox", "record_behavior", files=legacy, program=program)
    if not recorded["ok"]:
        return Verdict(None, "compiled", recorded["details"])

    def run(files: dict[str, str], tests: str, *, legacy: bool):
        names = [case.name for case in cases.cases]
        return tools.call("sandbox", "run_tests", files=files, tests=tests, names=names, legacy=legacy)

    observations = recorded["observations"]
    tests = xunit_tests(unit["id"], cases, observations, [project.root_namespace])
    # The same tests must pass on the legacy code. If not, its answers change from run to run and prove nothing.
    on_legacy, on_migrated = await asyncio.gather(
        run(legacy, xunit_tests(unit["id"], cases, observations, behavior.legacy_namespaces), legacy=True),
        run(files, tests, legacy=False),
    )
    if not on_legacy["ok"]:
        details = ["The generated tests fail on the legacy code, so they cannot judge this file:"]
        return Verdict(None, "compiled", details + on_legacy["details"])
    return Verdict(on_migrated["ok"], "behavior", on_migrated["details"], tests)
