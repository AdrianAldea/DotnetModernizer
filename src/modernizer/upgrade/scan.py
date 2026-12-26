"""Finds code that is known to behave differently in newer versions, with the Roslyn analyzer."""

import re

from langgraph.config import get_stream_writer

from ..tools import Toolbox, ToolError
from . import legacy, rules
from .workspace import Snapshot

# These changes are solved in the settings of the application, not in the line that they are found in.
# A solved one that stays on the list invites a model to solve it again instead of the next problem.
_SOLVED_BY = {
    "mvc-dates": r"RemoveType<\s*[\w.]*\bDateTimeModelBinderProvider\s*>",
    "mvc-json-numbers": r"NumberHandling\s*=\s*[\w.]*\bJsonNumberHandling\.Strict\b",
}


async def scan(snapshot: Snapshot, tools: Toolbox, source: float, target: int) -> list[dict]:
    """Find code that behaves differently somewhere between the two versions."""
    code = snapshot.texts(lambda path: path.endswith(".cs"))
    groups = compiled_together(snapshot.texts(rules.is_project), list(code))
    try:
        found = await tools.call("analysis", "find_breaking_changes", files=code, groups=groups)
    except ToolError as error:  # the comparison still works without the scan
        message = f"The scan for known breaking changes failed: {str(error)[:300]}"
        get_stream_writer()({"warning": message})
        return [{"id": "scan-failed", "since": target, "description": message, "file": "", "line": 0}]
    return without_solved([item for item in found["found"] if source < item["since"] <= target], code)


def without_solved(findings: list[dict], code: dict[str, str]) -> list[dict]:
    solved = {id for id, fix in _SOLVED_BY.items() if any(re.search(fix, text) for text in code.values())}
    return [item for item in findings if item["id"] not in solved]


def compiled_together(projects: dict[str, str], code: list[str]) -> list[dict[str, list[str]]]:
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
