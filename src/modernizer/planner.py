"""Turns analysis results into an ordered plan. Ordering is a graph problem, so no model is involved."""

from graphlib import CycleError, TopologicalSorter


class PlanError(ValueError):
    pass


def build_plan(analyses: dict[str, dict], targets: dict[str, str]) -> list[dict]:
    def key(kind: str, name: str) -> tuple[str, str]:
        return kind, name.lower() if kind == "sql" else name  # C# names are case-sensitive

    owners: dict[tuple[str, str], set[str]] = {}  # a partial class has several owners
    for unit_id, analysis in analyses.items():
        for name in analysis["declares"]:
            owners.setdefault(key(analysis["kind"], name), set()).add(unit_id)

    dependencies = {
        unit_id: {
            owner
            for name in analysis["references"]
            for owner in owners.get(key(analysis["kind"], name), ())
            if owner != unit_id
        }
        for unit_id, analysis in analyses.items()
    }
    try:
        order = list(TopologicalSorter(dependencies).static_order())
    except CycleError as error:
        raise PlanError(f"These files depend on each other: {' -> '.join(error.args[1])}") from error
    return [
        {
            "id": unit_id,
            "kind": analyses[unit_id]["kind"],
            "path": analyses[unit_id]["path"],
            "target": targets[unit_id],
            "depends_on": sorted(dependencies[unit_id]),
            "risks": analyses[unit_id]["risks"],
        }
        for unit_id in order
    ]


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
