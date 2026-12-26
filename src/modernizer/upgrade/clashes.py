"""Solves clashes between extension methods of the solution and new methods of .NET with the same name.

.NET 6 added `MinBy`, for example. A solution with an own `MinBy` does not compile any more, because the compiler
finds two methods that fit. The old version had only one of them, so the right answer needs no model.
"""

import re

from ..tools import Toolbox
from .workspace import Snapshot

_AMBIGUOUS = "CS0121"
_METHOD = re.compile(r"'([\w.]+)\.(\w+)(?:<[^()']*>)?\(")  # 'Shop.Extensions.MinBy<T, TKey>(


def is_from_dotnet(owner: str) -> bool:
    return owner.startswith(("System.", "Microsoft."))


def own_method(problem: dict) -> tuple[str, str] | None:
    """The class and the name of the method that the old version called, if only one of the two is from .NET."""
    methods = _METHOD.findall(problem["message"]) if problem["code"] == _AMBIGUOUS else []
    if len(methods) != 2 or methods[0][1] != methods[1][1]:
        return None
    own = [(owner, name) for owner, name in methods if not is_from_dotnet(owner)]
    return own[0] if len(own) == 1 else None


async def solve(problems: list[dict], snapshot: Snapshot, tools: Toolbox) -> tuple[dict[str, str], list[dict]]:
    """Return the changed files and a note about each call."""
    calls, notes = {}, {}
    for problem in problems:
        if problem["file"] in snapshot.paths and (method := own_method(problem)):
            owner, name = method[0].rpartition(".")[2], method[1]
            calls[f"{problem['file']}:{problem['line']}:{name}"] = owner
            text = f"Calls {owner}.{name} directly, because .NET has a method with the same name now"
            notes.setdefault(problem["file"], []).append({"file": problem["file"], "text": text})
    if not calls:
        return {}, []
    texts = {file: snapshot.read(file) for file in notes}
    changed = (await tools.call("analysis", "call_own_methods", files=texts, calls=calls))["files"]
    unique = [note for file in changed for index, note in enumerate(notes[file]) if note not in notes[file][:index]]
    return changed, unique
