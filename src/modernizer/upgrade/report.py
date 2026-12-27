"""Writes the upgraded solution, a patch for `git apply` and a report."""

import json
from pathlib import Path

from .compare import blocking, compared
from .conversation import result_number
from .frameworks import label, since
from .workspace import Workspace


def _count(amount: int, noun: str) -> str:
    return f"{amount} {noun}{'' if amount == 1 else 's'}"


def evidence(state: dict) -> str:
    """One sentence that says exactly how much is known about the result."""
    if state["outcome"] == "baseline_failed":
        return "The solution does not build on its current version, so there is nothing to compare with."
    if not state["built"]:
        return "The upgraded solution does not build."
    if not state["baseline"].get("built", True) and not state["baseline"]["outputs"]:
        return "It builds. Behavior was NOT compared, because the old version does not build here."
    counts = compared(state["baseline"])
    parts = []
    if counts["tests"]:
        parts.append(_count(counts["tests"], "test"))
    if counts["lines"]:
        parts.append(f"{_count(counts['lines'], 'output line')} of {_count(counts['programs'], 'program')}")
    if blocking(state["problems"]) and parts:
        return f"It builds, but it behaves differently. Compared: {' and '.join(parts)}."
    different = sum(item["kind"] == "edge" for item in state["problems"])
    edges = _edge_evidence(state.get("edges") or {}, different)
    if not parts:
        return f"It builds. Behavior was NOT compared, because there are no tests or checks.{edges}"
    return f"It builds and behaves like the old version in {' and '.join(parts)}.{edges}"


def _edge_evidence(edges: dict, different: int) -> str:
    """What calling the changed methods with edge cases has shown."""
    if different:
        return f" But {_count(different, 'changed method')} gave other results in edge cases."
    if edges.get("cases"):
        cases, methods = _count(edges["cases"], "edge case"), _count(edges["methods"], "changed method")
        return f" So did {methods} in {cases}."
    return ""


def describe(values: dict) -> dict:
    """The state in the form that the report, the command line and the web app use."""
    result = {"assessment": values.get("assessment"), "outcome": values.get("outcome", "")}
    result |= {key: values.get(key) or [] for key in ("problems", "history", "review", "remaining")}
    result |= {"usage": values.get("usage") or {}, "files": values.get("files") or {}}
    if rewritten := values.get("rewritten"):
        result["assessment"] = result["assessment"] | {"changes": result["assessment"]["changes"] + rewritten}
    result["review"] = [note for index, note in enumerate(result["review"]) if note not in result["review"][:index]]
    result["evidence"] = evidence(values) if result["outcome"] else ""
    result["baseline_note"] = (values.get("baseline") or {}).get("note", "")
    result["unstable"] = [
        *(values.get("baseline") or {}).get("unstable", []),
        *(values.get("edges") or {}).get("left_out", []),
    ]
    result["failing_before"] = (values.get("baseline") or {}).get("failing", [])
    return result


def folder(out: Path, state: dict) -> Path:
    """A new result does not replace an earlier one, because the person may already have edited those files."""
    number = result_number(state.get("history") or [])
    return out / f"after-message-{number}" if number else out


def _list(title: str, items: list[str], intro: str = "") -> list[str]:
    if not items:
        return []
    return ["", f"## {title}", "", *([intro, ""] if intro else []), *(f"- {item}" for item in items)]


def group_findings(findings: list[dict]) -> dict[str, dict[str, list[str]]]:
    """{description: {file: lines}}, because old code can print numbers in hundreds of places."""
    groups: dict[str, dict[str, list[str]]] = {}
    for item in findings:
        text = f"{item['description']} ({since(item['since'])})"
        lines = groups.setdefault(text, {}).setdefault(item["file"], [])
        if str(item["line"]) not in lines:
            lines.append(str(item["line"]))
    return groups


def _grouped(findings: list[dict]) -> list[str]:
    return [
        "\n".join([text, *(f"  - `{file}`, line {', '.join(lines)}" for file, lines in files.items())])
        for text, files in group_findings(findings).items()
    ]


def _place(item: dict) -> str:
    line = f":{item['line']}" if item.get("line") else ""
    return f"`{item['file']}{line}`: " if item.get("file") else ""


def write_report(workspace: Workspace, model: str, state: dict, out: Path) -> None:
    run = describe(state)
    assessment = run["assessment"]
    out.mkdir(parents=True, exist_ok=True)
    files = state.get("files") or {}
    if run["outcome"] != "baseline_failed":
        if not (out / "solution").exists():
            workspace.materialize(out / "solution", files)
        (out / "upgrade.patch").write_text(
            workspace.patch(files), encoding="utf-8", errors="surrogateescape", newline=""
        )

    title = f"{label(assessment['source'])} to {label(assessment['target'])}"
    lines = [f"# Upgrade report: {title}", "", f"**{run['evidence']}**", ""]
    if run["baseline_note"]:
        lines += [f"> {run['baseline_note']}", ""]
    if model == "replay":
        lines += ["> Recorded answers were used. They test the tool, not a model.", ""]
    if assessment["warning"]:
        lines += [f"> {assessment['warning']}", ""]
    if run["outcome"] != "baseline_failed":
        purpose = "" if run["outcome"] == "upgraded" else "It is not finished. To solve the open problems by hand: "
        lines += [f"{purpose}Apply it to your repository with `git apply upgrade.patch`, on a new branch."]

    lines += _list("Open problems", [_problem(item) for item in run["problems"]])
    lines += _list("Updated without AI", [f"`{item['file']}`: {item['text']}" for item in assessment["changes"]])
    packages = [f"{name}: {change['from']} to {change['to']}" for name, change in assessment["packages"].items()]
    lines += _list("Package updates", packages)
    lines += _code_changes(run["history"])
    lines += _list(
        "Check by hand", [f"`{item['file']}`: {item['text']}" for item in assessment["manual"] + run["review"]]
    )
    lines += _list(
        "Possible differences that remain",
        _grouped(run["remaining"]),
        "This code can behave differently in newer versions. Tests and checks may not cover them.",
    )
    lines += _list("Not compared", run["unstable"])
    lines += _list("Failed before the upgrade", run["failing_before"])
    if run["usage"].get("input_tokens"):
        lines += ["", f"Tokens: {run['usage']['input_tokens']:,} in, {run['usage']['output_tokens']:,} out"]
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    run["files"] = sorted(run["files"])
    (out / "report.json").write_text(json.dumps(run, indent=2), encoding="utf-8")


def _problem(item: dict) -> str:
    code = f"{item['code']} " if item["code"] else ""
    return f"{_place(item)}{code}{item['message']}".replace("\n", "\n  ")


def _build_errors(result: dict | None) -> list[dict]:
    """The errors of a change that was undone, completely or in some files."""
    if not result:
        return []
    failed = result["problems"] if result["event"] == "undone" else result.get("errors", [])
    return [item for item in failed if item["kind"] == "error"]


def _code_changes(history: list[dict]) -> list[str]:
    results = {entry["attempt"]: entry for entry in history if entry["event"] in ("kept", "undone")}
    lines = []
    for entry in history:
        if entry["event"] == "asked":
            lines += ["", "### Message to the AI", "", *(f"> {line}" for line in entry["message"].splitlines())]
        elif entry["event"] == "answered":
            lines += ["", "### Answer without a change", "", entry["explanation"]]
        if entry["event"] not in ("proposed", "rejected"):
            continue
        result = results.get(entry["attempt"])
        if entry["event"] == "rejected" or entry["reasons"]:
            verdict = "Rejected before it was tried: " + "; ".join(entry["reasons"])
        elif result and result["event"] == "undone":
            has_errors = any(item["kind"] == "error" for item in result["problems"])
            verdict = f"Undone, because it {'did not build' if has_errors else 'did not improve the result'}"
        elif result and result.get("dropped"):
            names = ", ".join(f"`{path}`" for path in result["dropped"])
            verdict = (
                f"Kept without the change in {names}, which did not build. Problems left: {len(result['problems'])}"
            )
        elif result and result["problems"]:
            verdict = f"Kept. Problems left: {len(result['problems'])}"
        else:
            verdict = "Kept. No problems left"
        lines += ["", f"### Attempt {entry['attempt']}", "", entry["explanation"], "", f"{verdict}."]
        if entry["edited"]:
            lines += ["", "Files: " + ", ".join(f"`{path}`" for path in entry["edited"])]
        if entry.get("skipped"):
            lines += ["", "Not used:", "", *(f"- {reason}" for reason in entry["skipped"])]
        if errors := _build_errors(result):
            lines += ["", "Build errors:", "", *(f"- {_problem(item)}" for item in errors)]
    return ["", "## Code changes", *lines] if lines else []
