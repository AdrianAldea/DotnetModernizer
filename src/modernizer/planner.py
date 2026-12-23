"""Turns analysis results into an ordered plan. Ordering is a graph problem, so no model is involved."""

from graphlib import CycleError, TopologicalSorter

from .project import Project


def _sql_dependencies(analyses: dict[str, dict]) -> dict[str, set[str]]:
    scripts = {name: analysis for name, analysis in analyses.items() if analysis["kind"] == "sql"}
    owners = {item.lower(): name for name, analysis in scripts.items() for item in analysis["declares"]}
    return {
        name: {owners[item.lower()] for item in analysis["references"] if item.lower() in owners} - {name}
        for name, analysis in scripts.items()
    }


def _merge_cycles(dependencies: dict[str, set[str]]) -> list[tuple[str, ...]]:
    """Group files that depend on each other, and return the groups in build order."""
    group_of = {name: (name,) for name in dependencies}
    while True:
        graph = {group: set() for group in group_of.values()}
        for name, needed in dependencies.items():
            graph[group_of[name]] |= {group_of[other] for other in needed} - {group_of[name]}
        try:
            return list(TopologicalSorter(graph).static_order())
        except CycleError as error:
            merged = tuple(sorted({name for group in error.args[1] for name in group}))
            group_of |= dict.fromkeys(merged, merged)


def build_plan(analyses: dict[str, dict], project: Project) -> list[dict]:
    """Return units in build order. A unit is one file, or several that cannot be compiled separately."""
    dependencies = _sql_dependencies(analyses)
    dependencies |= {
        name: set(analysis["dependsOn"]) for name, analysis in analyses.items() if analysis["kind"] == "csharp"
    }
    groups = _merge_cycles(dependencies)
    unit_of = {name: " + ".join(group) for group in groups for name in group}
    plan = []
    for group in groups:
        needed = {unit_of[other] for name in group for other in dependencies[name]} - {unit_of[group[0]]}
        plan.append(
            {
                "id": unit_of[group[0]],
                "kind": analyses[group[0]]["kind"],
                "sources": list(group),
                "paths": [analyses[name]["path"] for name in group],
                "target": project.target(list(group)),
                "depends_on": sorted(needed),
                "risks": [risk | {"file": name} for name in group for risk in analyses[name]["risks"]],
                "api": [line for name in group for line in analyses[name].get("api", [])],
            }
        )
    return plan


def ready_units(plan: list[dict], results: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    """Return (units that can start now, units blocked by a failed dependency)."""
    ready, blocked = [], []
    for unit in plan:
        if unit["id"] in results:
            continue
        states = [results.get(dependency, {}).get("status") for dependency in unit["depends_on"]]
        if any(state in ("escalated", "blocked") for state in states):
            blocked.append(unit)
        elif all(states):
            ready.append(unit)
    return ready, blocked


def upstream(plan: list[dict], unit_id: str) -> list[str]:
    """Return every direct and indirect dependency of a unit, in build order."""
    by_id = {unit["id"]: unit for unit in plan}
    needed, stack = set(), list(by_id[unit_id]["depends_on"])
    while stack:
        current = stack.pop()
        if current not in needed:
            needed.add(current)
            stack.extend(by_id[current]["depends_on"])
    return [unit["id"] for unit in plan if unit["id"] in needed]
