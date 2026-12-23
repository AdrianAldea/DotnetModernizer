"""Decides how one candidate is checked. The checks themselves run in the sandbox."""

import asyncio
from typing import NamedTuple

from .policy import violations
from .project import Project
from .tools import Toolbox


class Verdict(NamedTuple):
    ok: bool | None  # None when the check could not run
    level: str  # the evidence, see docs/architecture.md
    details: list[str]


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

    # Most candidates compile, so do not wait for the build. If it fails, the comparison is ignored.
    built, compared = await asyncio.gather(
        build,
        tools.call(
            "sandbox",
            "compare_behavior",
            legacy_files={name: project.read(f"{project.csharp_dir}/{name}") for name in behavior.legacy_files},
            migrated_files=files,
            harness=project.read(behavior.harness),
            cases=project.read(behavior.cases),
        ),
    )
    if not built["ok"]:
        return Verdict(built["ok"], "compiled", built["details"])
    return Verdict(compared["ok"], "compiled" if compared["ok"] is None else "behavior", compared["details"])
