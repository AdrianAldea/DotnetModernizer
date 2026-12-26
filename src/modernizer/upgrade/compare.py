"""Decides what is wrong after an upgrade by comparing it with the old version."""

import difflib
import re

from .frameworks import FRAMEWORK, moniker, sdk_tag
from .rules import is_relevant

# NU1701 says that a package was made for .NET Framework, so it may fail when it is used.
_OBSOLETE = ("SYSLIB", "ASPDEPR", "EXTOBSOLETE", "NU1701")


EDGE_ATTEMPTS = 2  # after the normal attempts


def is_obsolete(code: str) -> bool:
    return code.startswith(_OBSOLETE) or code in ("CS0612", "CS0618", "CS0619")


def neutral(line: str, version: float) -> str:
    """Hide where a program prints the version of .NET itself, for example in the path of its own folder.

    Newer language data (ICU) also has a narrow space before AM and PM. That depends on the system, not on .NET.
    """
    line = line.replace("\u202f", " ")
    name = r"net\d+" if version == FRAMEWORK else re.escape(moniker(version))
    line = re.sub(rf"(?<=[/\\]){name}(?![\w-]|\.\d)", "net", line)
    tag = re.escape("4.0" if version == FRAMEWORK else sdk_tag(version))
    line = re.sub(rf"(?<=\.NET ){tag}\.\d+|(?<=App[/\\]){tag}\.\d+", "x", line)
    return re.sub(rf"(?<=Version=){tag}\.0\.0", "x", line)


_FAILED_REQUEST = re.compile(r" => (no response|500 )")


def program_name(program: dict) -> str:
    return " ".join([program["project"], *program.get("args", [])])


_CRASHED = 134  # the exit code of modern .NET on Linux


def _exit_code(run: dict) -> int:
    """Mono ends with code 1 after an unhandled exception."""
    return _CRASHED if run["exit"] == 1 and "Unhandled Exception:" in run["stderr"] else run["exit"]


def expectations(result: dict, programs: list[dict], version: float) -> dict:
    """What the old version does, from two runs of it. Whatever differs between them cannot be compared.

    Output that was recorded by a person replaces what was seen here.
    """
    first, second = result["rounds"] or [{"tests": {}, "programs": {}}] * 2
    unstable, tests = [], {}
    for name, test in first["tests"].items():
        if test["outcome"] != second["tests"].get(name, {}).get("outcome"):
            unstable.append(f"The test {name} gives different results in two runs")
        elif test["outcome"] == "Passed":
            tests[name] = "Passed"
    outputs = {}
    for index, program in enumerate(programs):
        key = str(index)
        if program.get("recorded") is not None:
            name = program_name(program)
            outputs[key] = {"name": name, "lines": program["recorded"], "ignored": [], "exit": 0}
        elif result["rounds"]:
            may_fail = program.get("auto") or result.get("stand_in") or not result["built"]
            output, reason = _expected_output(
                program, first["programs"].get(key), second["programs"].get(key), may_fail
            )
            if output:
                outputs[key] = output
            if reason:
                unstable.append(f"{program_name(program)}{reason}")
    obsolete = {f"{item['code']} {item['file']}" for item in result["diagnostics"] if is_obsolete(item["code"])}
    failing = [name for name, test in first["tests"].items() if test["outcome"] == "Failed"]
    return {
        "version": version,
        "built": result["built"],
        "tests": tests,
        "outputs": outputs,
        "unstable": unstable,
        "failing": failing,
        "obsolete": sorted(obsolete),
    }


def _expected_output(program: dict, one: dict | None, two: dict | None, may_fail: bool) -> tuple[dict | None, str]:
    """Return what two runs of a program agree on, and what cannot be compared, as the end of a sentence."""
    if program.get("skip"):
        return None, " is not a program of .NET Framework, so it was not run"
    if not one or not two or _shape(one) != _shape(two):
        return None, " behaves differently in two runs"
    if one["exit"] == 124 or one["endless"]:
        return None, " did not finish, or printed without end"
    failed = one["exit"] != 0 or not one["lines"] or one["lines"][0].endswith("no response")
    if failed and may_fail:
        # It cannot run here, for example because it needs a database, arguments or its own old version.
        is_worth_saying = one["exit"] != 0 or program.get("requests")
        return None, " does not run here without help" if is_worth_saying else ""
    pairs = zip(one["lines"], two["lines"], strict=True)
    ignored = [number for number, (left, right) in enumerate(pairs) if left != right]
    output = {"name": program_name(program), "lines": one["lines"], "ignored": ignored, "exit": _exit_code(one)}
    return output, f": {len(ignored)} of {len(one['lines'])} lines change with every run" if ignored else ""


def _shape(run: dict) -> tuple:
    return run["endless"], run["exit"], 0 if run["endless"] else len(run["lines"])


def compared(expected: dict) -> dict[str, int]:
    lines = sum(len(item["lines"]) - len(item["ignored"]) for item in expected["outputs"].values())
    return {"tests": len(expected["tests"]), "lines": lines, "programs": len(expected["outputs"])}


def find_problems(result: dict, expected: dict, version: int) -> list[dict]:
    """Return problems in order of importance: errors, then different behavior, then obsolete APIs."""

    def problem(kind: str, message: str, file: str = "", line: int = 0, code: str = "", count: int = 1) -> dict:
        return {"kind": kind, "message": message, "file": file, "line": line, "code": code, "count": count}

    problems = [
        problem("error", item["message"], item["file"], item["line"], item["code"])
        for item in result["diagnostics"]
        if item["severity"] == "error"
    ]
    if not result["built"]:
        return problems or [problem("error", f"The build failed: {result['output']}")]

    current = result["rounds"][0] if result["rounds"] else {"tests": {}, "programs": {}}
    for name in expected["tests"]:
        test = current["tests"].get(name)
        if test is None:
            problems.append(problem("behavior", f"The test {name} passed before and did not run now"))
        elif test["outcome"] != "Passed":
            problems.append(problem("behavior", f"The test {name} passed before and fails now: {test['message']}"))
    for index, before in expected["outputs"].items():
        after = current["programs"].get(index, {"lines": [], "exit": -1, "stderr": ""})
        differences = _differences(before, after["lines"], expected["version"], version)
        if after["exit"] != before["exit"]:
            differences.append(f"exit code before: {before['exit']} | now: {after['exit']}")
        if differences:
            shown = "\n".join(differences[:20])
            message = f"The output of {before['name']} changed:\n{shown}"
            # A web app writes the reason for a failed request to its log.
            has_failed = after["exit"] != before["exit"] or any(_FAILED_REQUEST.search(line) for line in after["lines"])
            if has_failed and after["stderr"]:
                message += f"\n{after['stderr'][-3000:]}"
            problems.append(problem("behavior", message, count=len(differences)))
    for item in result["diagnostics"]:
        is_new = f"{item['code']} {item['file']}" not in expected["obsolete"]
        if is_obsolete(item["code"]) and item["severity"] == "warning" and is_new:
            problems.append(problem("obsolete", item["message"], item["file"], item["line"], item["code"]))
    return problems


def _differences(before: dict, lines: list[str], old_version: int, new_version: int) -> list[str]:
    def is_different(number: int, old: str, new: str) -> bool:
        return number not in before["ignored"] and neutral(old, old_version) != neutral(new, new_version)

    pairs = list(enumerate(zip(before["lines"], lines, strict=False)))
    differences = [f"before: {old} | now: {new}" for number, (old, new) in pairs if is_different(number, old, new)]
    if len(before["lines"]) == len(lines):
        old_lines = sorted(neutral(line, old_version) for line in before["lines"])
        if differences and old_lines == sorted(neutral(line, new_version) for line in lines):
            return ["The lines are the same, but their order changed. The first difference:", differences[0]]
        return differences
    # After a missing or an extra line, all later lines are different. Only the first one says something.
    summary = f"before: {len(before['lines'])} lines | now: {len(lines)} lines"
    extra = [f"now: {line}" for line in lines[len(pairs) :][:5]] or [
        f"before: {line} | now: (nothing)" for line in before["lines"][len(pairs) :][:5]
    ]
    return [summary, *(differences[:1] or extra)]


def blocking(problems: list[dict]) -> list[dict]:
    """Errors and changed behavior. Obsolete APIs still work, and a person decides whether an edge case can happen."""
    return [item for item in problems if item["kind"] in ("error", "behavior")]


def edge_cases(problems: list[dict]) -> list[dict]:
    return [item for item in problems if item["kind"] == "edge"]


def may_try_again(problems: list[dict], attempt: int, max_attempts: int) -> bool:
    """Edge cases are found last, when the attempts are often used up, so they get some of their own."""
    has_extra = edge_cases(problems) and not blocking(problems)
    return bool(problems) and attempt < max_attempts + (EDGE_ATTEMPTS if has_extra else 0)


def next_to_solve(problems: list[dict], is_extra: bool = False) -> list[dict]:
    """One kind of problem at a time, because small models mix them up and break both.

    Edge cases come last. Some cannot be solved, and they must not use up the attempts for the rest.
    The extra attempts are only for them.
    """
    if is_extra:
        return edge_cases(problems)
    return blocking(problems) or [item for item in problems if item["kind"] == "obsolete"] or problems


def _without_places(problems: list[dict]) -> list[tuple]:
    """Lines move when code above them changes."""
    return [(item["kind"], item["code"], item["file"], item["message"], item["count"]) for item in problems]


def is_same(new: list[dict], old: list[dict]) -> bool:
    return _without_places(new) == _without_places(old)


def is_better(new: list[dict], new_built: bool, old: list[dict], old_built: bool) -> bool:
    """Should the next attempt continue from the new state? Otherwise the change is undone."""
    if new_built != old_built:
        return new_built
    if not new_built:
        # Fixing one error often uncovers others that the compiler could not reach before.
        return any(item not in new for item in old)

    if new and is_same(new, old):
        return False  # a guess without any effect would only hide the original code from the next attempt

    def size(problems: list[dict]) -> tuple[int, int, int]:
        """Edge cases are only checked when tests and output are right, so finding some is no step back then."""
        edges = sum(item["count"] for item in problems if item["kind"] == "edge")
        return sum(item["count"] for item in blocking(problems)), edges, len(problems)

    return size(new) <= size(old)


def added_lines(before: str, after: str) -> set[int]:
    """The numbers of the lines in `after` that are new or changed."""
    matcher = difflib.SequenceMatcher(None, before.splitlines(), after.splitlines(), autojunk=False)
    blocks = [range(start, end) for tag, _, _, start, end in matcher.get_opcodes() if tag != "equal"]
    return {number + 1 for block in blocks for number in block}


def only_trades_errors(new: list[dict], old: list[dict], added: dict[str, set[int]]) -> bool:
    """Do the changed lines themselves not compile, without fewer errors in total?

    Otherwise a fix that replaces one error by another one is kept. The next attempt then starts from a line that
    the model made up, and can turn it back into the first error, again and again.
    Errors in other lines are different: the compiler may not have reached them before.
    """
    new, old = ([item for item in problems if item["kind"] == "error"] for problems in (new, old))
    known = {(item["code"], item["file"], item["message"]) for item in old}
    others = [item for item in new if (item["code"], item["file"], item["message"]) not in known]
    are_own = all(item["line"] in added.get(item["file"], set()) for item in others)
    return len(new) >= len(old) > 0 and bool(others) and are_own


def without_errors(
    before: dict[str, str | None], after: dict[str, str | None], problems: list[dict], known: set[str]
) -> tuple[dict[str, str | None], list[str]]:
    """Take back the changed files that do not compile, so that one bad edit does not cost the good ones.

    Return the files without them, and their names. No names mean that there is nothing to separate: the errors
    are elsewhere too, every changed file has one, or the change also needs a new file or a package.
    `known` are the files that existed before the change.
    """
    changed = {path for path, text in after.items() if text != before.get(path)}
    broken = {item["file"] for item in problems if item["kind"] == "error"}
    if not broken or not broken < changed or any(path not in known or is_relevant(path) for path in changed):
        return before, []
    restored = {path: before[path] for path in broken if path in before}
    return {path: text for path, text in after.items() if path not in broken} | restored, sorted(broken)
