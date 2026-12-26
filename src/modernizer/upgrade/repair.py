"""Asks the model for a fix: what it gets to see, and which package changes it may make.

`fixer.guard` checks the edits of source files. The checks for packages are here, because they need NuGet.
"""

import re
from collections.abc import Callable
from pathlib import PurePosixPath

from ..knowledge import KnowledgeBase
from ..policy import redact
from . import conversation, rules
from .compare import edge_cases
from .fixer import Fixer, PackageChange, Proposal
from .legacy import Lookup
from .workspace import SOURCE_SUFFIXES, Snapshot

SHOWN_CHARACTERS = 120_000
MAX_READS = 3
SHOWN_ATTEMPTS = 8  # a long conversation must still fit into the context of a local model


def add_usage(left: dict, right: dict) -> dict:
    return {key: left.get(key, 0) + right.get(key, 0) for key in left | right}


async def ask_for_fix(
    fixer: Fixer,
    knowledge: KnowledgeBase,
    snapshot: Snapshot,
    state: dict,
    attempt: int,
    problems: list[dict],
    findings: list[dict],
) -> tuple[Proposal, dict]:
    """Return the proposal and the usage. An answer that cannot help is asked for once more within the attempt.

    `problems` are the ones to solve now, and `findings` are the known breaking changes that are in the code now.
    """
    history = state.get("history", [])
    proposal, usage = await _ask(fixer, knowledge, snapshot, state, attempt, problems, findings)
    if not (reason := repeated(proposal, history) or _why_empty(proposal)):
        return proposal, usage
    # The second question leaves out all earlier edits, because models tend to copy what they see.
    useless = {"attempt": attempt, "event": "rejected", "explanation": proposal.explanation, "reasons": [reason]}
    history = [entry | {"edits": [], "packages": []} for entry in history] + [useless | {"repeated": True}]
    proposal, again = await _ask(fixer, knowledge, snapshot, state | {"history": history}, attempt, problems, findings)
    return proposal, add_usage(usage, again)


def _why_empty(proposal: Proposal) -> str:
    is_empty = proposal.edits and not proposal.packages and all(edit.old == edit.new for edit in proposal.edits)
    return "The edits change nothing, because `old` and `new` are the same" if is_empty else ""


async def _ask(
    fixer: Fixer,
    knowledge: KnowledgeBase,
    snapshot: Snapshot,
    state: dict,
    attempt: int,
    problems: list[dict],
    findings: list[dict],
) -> tuple[Proposal, dict]:
    """The model may ask for more files a few times before it decides."""
    assessment = state["assessment"]
    edge_files = list(dict.fromkeys(item["file"] for item in edge_cases(problems)))
    # These breaking changes are gone from the code, but their notes say how to replace them completely.
    replaced = [item for item in assessment["findings"] if item["file"] in edge_files]
    request = {
        "upgrade": rules.describe_path(assessment["source"], assessment["target"]),
        "attempt": attempt,
        "problems": with_code(problems[:30], snapshot),
        "known_breaking_changes_in_this_code": with_code(findings[:50], snapshot),
        "notes": _notes(knowledge, problems, replaced + findings, assessment["oldest"]),
        "files": {},
        "other_files": [path for path in sorted(snapshot.paths) if PurePosixPath(path).suffix in SOURCE_SUFFIXES][:500],
        "packages": sorted({f"{item.id} {item.version}" for item in rules.packages(snapshot.texts(rules.is_msbuild))}),
        "usings_outside_the_files": outside_usings(snapshot),
        "history": earlier_attempts(state.get("history", []))[-SHOWN_ATTEMPTS:],
        "repeats": sum(entry.get("repeated", False) for entry in state.get("history", [])),
    }
    named, changed_files = [], []
    if message := conversation.for_model(state.get("history", [])):
        others = [item for item in state["problems"] if item not in problems]
        request |= message | {"other_open_problems": with_code(others[:10], snapshot)}
        said = [message["message"], *(item["text"] for item in message["earlier_conversation"])]
        named = _files_named_in(said, snapshot.paths)
        # The person can mean a problem that is not listed, and most likely in code that the model wrote.
        changed_files = _files_of_model(state["history"])
    if edge_files:
        # The model sees only its own code otherwise, and keeps the line that causes the difference.
        request["original_files_with_the_right_results"] = _shown(edge_files, Snapshot(snapshot.workspace).read)
    # Also the files whose finding is gone, because an earlier fix there can be wrong.
    shown, usage, reads = _files_to_show(problems, findings + assessment["findings"], snapshot.paths), {}, 0
    shown = list(dict.fromkeys([*named, *shown, *(path for path in changed_files if path in snapshot.paths)]))
    while True:
        proposal, used = await fixer.propose(request | {"files": _shown(shown, snapshot.read)}, assessment["source"])
        usage = add_usage(usage, used.model_dump())
        wanted = [path for path in proposal.read if path in snapshot.paths and path not in shown]
        if proposal.edits or proposal.packages or not wanted or reads == MAX_READS:
            return proposal, usage
        shown, reads = [*wanted, *shown], reads + 1


_GLOBAL_USING = re.compile(r"^[ \t]*global\s+using\s+[^;\n]+;", re.MULTILINE)
_USING_ITEM = re.compile(r"<Using\b[^>]*>")
_IMPLICIT_USINGS = re.compile(r"<ImplicitUsings>\s*(?:enable|true)\s*<", re.IGNORECASE)


def outside_usings(snapshot: Snapshot) -> dict[str, list[str]]:
    """{file: usings} that hold for whole projects. A model cannot see them in the file that it edits."""
    found = {}
    for path, text in snapshot.texts(lambda path: path.endswith(".cs") or rules.is_msbuild(path)).items():
        if path.endswith(".cs"):
            usings = [" ".join(match.split()) for match in _GLOBAL_USING.findall(text)]
        else:
            usings = ["ImplicitUsings is on"] if _IMPLICIT_USINGS.search(text) else []
            usings += _USING_ITEM.findall(text)
        if usings:
            found[path] = usings
    return found


def with_code(items: list[dict], snapshot: Snapshot) -> list[dict]:
    """Add the text of the line that each problem or finding names, because models count lines badly."""
    result = []
    for item in items:
        lines = snapshot.read(item["file"]).splitlines() if item["file"] in snapshot.paths else []
        code = "".join(lines[item["line"] - 1 : item["line"]]).strip() if item["line"] else ""
        result.append(item | ({"code_line": redact(code)} if code else {}))
    return result


def repeated(proposal: Proposal, history: list[dict]) -> str:
    """The reason against a proposal that already failed in this form, or an empty text."""
    edits = [edit.model_dump() for edit in proposal.edits]
    packages = [package.model_dump() for package in proposal.packages]
    for entry in earlier_attempts(history):
        is_same = edits == entry.get("edits") and packages == entry.get("packages", [])
        if edits and is_same and entry["result"] != "kept":
            return f"These are the same edits as in attempt {entry['attempt']}, which failed"
    return ""


def earlier_attempts(history: list[dict]) -> list[dict]:
    """What became of each attempt. Edits that are not in the files any more are shown, so that they can be corrected.

    Without them, the line numbers of the errors point into text that the model never sees.
    """
    results = {entry["attempt"]: entry for entry in history if entry["event"] in ("kept", "undone")}
    attempts = []
    for entry in history:
        if entry["event"] not in ("proposed", "rejected"):
            continue
        result, edits = results.get(entry["attempt"], {}), entry.get("edits", [])
        shown = {"attempt": entry["attempt"], "explanation": entry["explanation"]}
        if entry.get("repeated"):  # without the edits, because a model tends to copy what it sees
            shown |= {"result": "rejected, it repeats an earlier answer. Find another cause", "why": entry["reasons"]}
        elif entry["reasons"]:
            shown |= {"result": "rejected, no edit is in the files", "reasons": entry["reasons"], "edits": edits}
        elif result.get("event") == "undone":
            shown |= {"result": "undone, no edit is in the files", "edits": edits, "caused": result["problems"][:10]}
        elif dropped := result.get("dropped"):
            undone = [edit for edit in edits if PurePosixPath(edit["file"]).as_posix() in dropped]
            shown |= {"result": f"kept, but undone in {', '.join(dropped)}", "undone_edits": undone}
            shown["caused"] = result["errors"][:10]
        else:
            shown["result"] = "kept"
        if entry.get("packages") and "edits" in shown:
            shown["packages"] = entry["packages"]
        if entry.get("skipped"):
            shown["not_applied"] = entry["skipped"]
        attempts.append(shown)
    return attempts


# Models add these from habit. Their types are in every version since .NET 8, and an old package can only do harm.
_INCLUDED = set(
    """
    system.buffers system.collections.immutable system.componentmodel.annotations system.data.datasetextensions
    system.diagnostics.diagnosticsource system.formats.asn1 system.memory system.net.http system.net.http.json
    system.numerics.vectors system.reflection.metadata system.runtime.compilerservices.unsafe
    system.text.encoding.codepages system.text.encodings.web system.text.json system.threading.channels
    system.threading.tasks.dataflow system.threading.tasks.extensions system.valuetuple
    """.split()
)


async def change_packages(proposal: Proposal, snapshot: Snapshot, lookup: Lookup) -> tuple[dict[str, str], list[str]]:
    """Return the changed project files, and the reasons against the changes that are not allowed."""
    texts = snapshot.texts(rules.is_msbuild)
    used = {package.id.lower() for package in rules.packages(texts)}
    # .NET Framework and .NET Standard do need them.
    needs_packages = any(re.search(r"\bnet4\d|netstandard|<TargetFrameworkVersion>", text) for text in texts.values())
    added, wanted, rejected = {}, {}, []
    for change in proposal.packages:
        is_new = change.id.lower() not in used
        if is_new and change.id.lower() in _INCLUDED and not needs_packages:
            rejected.append(f"{change.id}: .NET contains this already, so it needs no package")
        elif reason := await _why_not(change, is_new, snapshot.paths, lookup):
            rejected.append(f"{change.id}: {reason}")
        elif is_new:
            added |= rules.add_packages(texts | added, change.project, {change.id: change.version})
        else:
            wanted[change.id] = change.version
    return added | rules.set_versions(texts | added, wanted), rejected


async def _why_not(change: PackageChange, is_new: bool, known: set[str], lookup: Lookup) -> str:
    # Both end up in a project file, where other text could become a command.
    is_name = re.fullmatch(r"[\w.\-]+", change.id)
    if not is_name or not re.fullmatch(r"\d+(\.\d+){1,3}(-[\w.\-]+)?", change.version):
        return "Not a valid package name and version"
    if is_new and (reason := why_not_add(change, known)):
        return reason
    available = await lookup(change.id)
    if available is not None and change.version not in available:
        return f"Version {change.version} does not exist"
    return ""


def why_not_add(change: PackageChange, known: set[str]) -> str:
    """Names from a model can be wrong, and anyone can publish a package under a wrong name.

    NuGet reserves these prefixes for Microsoft.
    """
    if not change.id.startswith(("Microsoft.", "System.")):
        return "The solution does not use this package. Only packages from Microsoft can be added"
    if change.project not in known or not rules.is_project(change.project):
        return "`project` must be the project file that needs this package"
    return ""


def new_packages(files: dict[str, str], read: Callable[[str], str]) -> list[dict]:
    notes = []
    for path, text in files.items():
        before = {package.id for package in rules.packages({path: read(path)})}
        names = [package.id for package in rules.packages({path: text}) if package.id not in before]
        notes += [{"file": path, "text": f"The AI added the package {name}."} for name in names]
    return notes


def _files_to_show(problems: list[dict], findings: list[dict], known: set[str]) -> list[str]:
    """Files with errors first. Changed behavior has no location, so the suspects are shown for it."""
    paths = [item["file"] for item in problems]
    if any(item["kind"] == "behavior" for item in problems):
        paths += [item["file"] for item in findings]
        # A stack trace names the file that failed.
        text = "\n".join(item["message"] for item in problems)
        paths += [path for path in sorted(known) if path.endswith(".cs") and f"/{path}:line" in text]
    return [path for path in dict.fromkeys(paths) if path in known]


def _files_named_in(texts: list[str], known: set[str]) -> list[str]:
    """The source files that these texts name, with or without their folder. Files of the first text come first."""
    sources = [path for path in sorted(known) if PurePosixPath(path).suffix in SOURCE_SUFFIXES]
    found = []
    for text in texts:
        text = text.replace("\\", "/").lower()
        for path in sources:
            name = re.escape(PurePosixPath(path).name.lower())
            if path.lower() in text or re.search(rf"(?<![\w./-]){name}(?!\w)", text):
                found.append(path)
    return list(dict.fromkeys(found))


def _files_of_model(history: list[dict]) -> list[str]:
    """The files that it changed or tried to change, the latest first."""
    return list(dict.fromkeys(path for entry in reversed(history) for path in entry.get("edited", [])))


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
