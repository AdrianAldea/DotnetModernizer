"""Writes the migrated files and a report that states how strongly each one was verified."""

import json
from pathlib import Path

from .characterization import class_name

LEVELS = {
    "behavior": "Passes xUnit tests recorded from the legacy code",
    "executed": "Ran on PostgreSQL and passed its assertions",
    "compiled": "Compiles only; behavior was NOT tested",
    "not executed": "NOT executed",
    "none": "Not attempted",
}
FAILURES = {
    "behavior": "Fails xUnit tests recorded from the legacy code",
    "executed": "Failed on PostgreSQL",
    "compiled": "Does not compile",
    "policy": "Rejected by policy rules",
}


def metrics(results: dict[str, dict]) -> dict:
    passed = [result for result in results.values() if result["status"] == "passed"]
    return {
        "units": len(results),
        "passed": len(passed),
        "passed_first_attempt": sum(result["attempts"] == 1 for result in passed),
        "passed_after_reflection": sum(result["attempts"] > 1 for result in passed),
        "needs_review": sum(result["status"] == "needs_review" for result in results.values()),
        "escalated": sum(result["status"] == "escalated" for result in results.values()),
        "blocked": sum(result["status"] == "blocked" for result in results.values()),
    }


def write_report(name: str, model: str, plan: list[dict], results: dict[str, dict], out: Path) -> dict:
    summary = metrics(results)
    lines = [f"# Migration report: {name}", "", f"Model: `{model}`", ""]
    if model == "replay":
        lines += ["> Recorded answers were used. These numbers test the pipeline, not a model.", ""]
    lines += ["| Metric | Value |", "|---|---|"]
    lines += [f"| {key.replace('_', ' ')} | {value} |" for key, value in summary.items()]
    lines += ["", "| Source | Target | Status | Attempts | Evidence |", "|---|---|---|---|---|"]
    for unit in plan:
        result = results[unit["id"]]
        evidence = (FAILURES if result["status"] == "escalated" else LEVELS)[result["level"]]
        lines.append(f"| {unit['id']} | {unit['target']} | {result['status']} | {result['attempts']} | {evidence} |")
    for unit in plan:
        result = results[unit["id"]]
        path = out / ("sql" if unit["kind"] == "sql" else "src") / unit["target"]
        accepted = result["status"] in ("passed", "needs_review")
        _write_or_remove(path, result["code"] if accepted else "")
        if unit["kind"] == "csharp":
            tests = result.get("tests", "") if accepted else ""
            _write_or_remove(out / "tests" / f"{class_name(unit['id'])}.cs", tests)
        if result["history"] or result.get("notes") or result["status"] == "needs_review":
            lines += ["", f"## {unit['id']}"]
            lines += ["", f"Model notes: {result['notes']}"] if result.get("notes") else []
            if result["status"] == "needs_review":
                lines += ["", "Needs review:", "", "```text", *result["details"], "```"]
            for entry in result["history"]:
                lines += ["", f"Attempt {entry['attempt']} failed:", "", "```text", entry["failure"], "```"]
                lines += ["", f"Lesson: {entry['lesson']}"] if entry["lesson"] else []
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "report.json").write_text(json.dumps({"metrics": summary, "results": results}, indent=2), "utf-8")
    return summary


def _write_or_remove(path: Path, text: str) -> None:
    if text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    else:
        path.unlink(missing_ok=True)  # an earlier run may have left a version that passed
