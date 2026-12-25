"""Calls the methods that the model changed with edge cases, on the old and on the new version.

Tests and program output show only what somebody thought of. Here, `probe/Probe.cs` makes up the arguments,
and the old version says what the right results are. No model takes part in this.
"""

import posixpath
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from . import frameworks, legacy, rules
from .compare import neutral
from .workspace import Snapshot

PROBE = Path(__file__).parent / "probe" / "Probe.cs"
# Projects do not compile files below a folder that starts with a dot.
FOLDER = ".modernizer-probe"
MAX_METHODS = 20
MAX_SHOWN = 6
# Seconds for one call, and how many calls may take longer. The new version gets more time, so that a call that
# does not end there is slower by far.
_PATIENCE = {"old": ("1", "5"), "new": ("10", "3")}
_NO_ANSWER = "did not finish"

# files to add, projects to build, programs to run
Run = Callable[[dict[str, str], list[str], list[dict]], Awaitable[dict]]


@dataclass(frozen=True)
class Side:
    """One version of the solution."""

    version: float
    projects: dict[str, str]  # its project files with their text
    run: Run  # builds and runs additional programs together with the solution


def changed_code(old: Snapshot, new: Snapshot) -> tuple[dict[str, str], dict[str, str]]:
    """The C# files that exist in both versions with a different text."""
    shared = sorted(path for path in old.paths & new.paths if path.endswith(".cs") and path in new.changed)
    names = [path for path in shared if old.read(path) != new.read(path)]
    return {path: old.read(path) for path in names}, {path: new.read(path) for path in names}


def name_of(method: dict) -> str:
    """Occupancy.Percent, Order.Total for a property, or new Order."""
    kind = method["type"].rpartition(".")[2].replace("+", ".")
    name = method["name"]
    if name.startswith("<"):  # the compiler's name for code outside of a method
        return kind
    return f"new {kind}" if name == ".ctor" else f"{kind}.{name.removeprefix('get_')}"


def owner_of(file: str, projects: dict[str, str]) -> str:
    """The project whose folder contains the file, the deepest one first, or a project that links to the file."""
    owners = [path for path in projects if file.startswith(posixpath.dirname(path) + "/") or "/" not in path]
    links = [path for path, text in projects.items() if posixpath.basename(file) in text]
    return max(owners, key=lambda path: len(posixpath.dirname(path)), default=links[0] if links else "")


def probe_project(project: str, framework: str) -> str:
    """A program that refers to `project`. The build files of the solution do not apply to it."""
    return f"""<Project>
  <PropertyGroup>
    <ImportDirectoryBuildProps>false</ImportDirectoryBuildProps>
    <ImportDirectoryBuildTargets>false</ImportDirectoryBuildTargets>
    <ImportDirectoryPackagesProps>false</ImportDirectoryPackagesProps>
  </PropertyGroup>
  <Import Project="Sdk.props" Sdk="Microsoft.NET.Sdk" />
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>{framework}</TargetFramework>
    <AssemblyName>ModernizerProbe</AssemblyName>
    <LangVersion>7.3</LangVersion>
    <EnableWindowsTargeting>true</EnableWindowsTargeting>
    <SatelliteResourceLanguages>en</SatelliteResourceLanguages>
  </PropertyGroup>
  <ItemGroup>
    <ProjectReference Include="../../{project}" />
    <!-- Edge cases such as "a list of int.MaxValue items" must fail and not use up the container. -->
    <RuntimeHostConfigurationOption Include="System.GC.HeapHardLimit" Value="1000000000" />
  </ItemGroup>
  <Import Project="Sdk.targets" Sdk="Microsoft.NET.Sdk" />
</Project>
"""


def framework_for(project: str, texts: dict[str, str], version: float) -> str:
    """The framework of the probe: the one of the project, or a program that can use the library."""
    names = legacy.framework_of(project, texts).replace(" ", "").split(";")
    fitting = [name for name in names if frameworks.is_moniker_of(name, version)]
    default = "net48" if version == frameworks.FRAMEWORK else frameworks.moniker(version)
    return fitting[0] if fitting else default


async def probe(methods: list[dict], old: Side, new: Side) -> dict:
    """Call the methods in both versions, and report other results as problems of the kind "edge".

    Return {"methods", "cases", "problems", "left_out"}. What could not be compared is always in `left_out`.
    """
    chosen, left_out = _choose(methods, {path: text for path, text in new.projects.items() if path in old.projects})
    found = {"methods": 0, "cases": 0, "problems": [], "left_out": left_out}
    if not chosen:
        return found
    before = await _run(chosen, old, _PATIENCE["old"])
    after = await _run(chosen, new, _PATIENCE["new"])
    for index, (method, _) in enumerate(chosen):
        rounds = [_answers(result, str(index)) for result in [*before["rounds"], *after["rounds"]]]
        reason, cases, differences = _compare(rounds, old.version, new.version)
        if reason:
            left_out.append(_left_out(method, reason))
            continue
        found["methods"] += 1
        found["cases"] += cases
        if differences:
            found["problems"].append(_problem(method, cases, differences))
    return found


def _choose(methods: list[dict], files: dict[str, str]) -> tuple[list[tuple[dict, str]], list[str]]:
    """Return the methods that can be called, each with its project, and the reasons against the others."""
    chosen, left_out = [], []
    projects = {path: text for path, text in files.items() if rules.is_project(path)}
    for method in methods:
        project = owner_of(method["file"], projects)
        reason = method["reason"] or ("" if project else "its project was not found")
        if not reason and len(chosen) == MAX_METHODS:
            reason = f"only {MAX_METHODS} methods are checked"
        if reason:
            left_out.append(_left_out(method, reason))
        else:
            chosen.append((method, project))
    return chosen, left_out


async def _run(chosen: list[tuple[dict, str]], side: Side, patience: tuple[str, str]) -> dict:
    projects = list(dict.fromkeys(project for _, project in chosen))
    folders = {project: f"{FOLDER}/{index}" for index, project in enumerate(projects)}
    files, code = {}, PROBE.read_text("utf-8")
    for project, folder in folders.items():
        framework = framework_for(project, side.projects, side.version)
        files |= {f"{folder}/Probe.csproj": probe_project(project, framework), f"{folder}/Probe.cs": code}
    programs = []
    for method, project in chosen:
        literals = [text for text in method["literals"] if "\0" not in text]
        arguments = [method["type"], method["name"], ",".join(method["parameters"]), *patience, *literals]
        programs.append({"project": f"{folders[project]}/Probe.csproj", "args": arguments})
    return await side.run(files, [path for path in files if rules.is_project(path)], programs)


def _left_out(method: dict, reason: str) -> str:
    return f"Edge cases of {name_of(method)}, because {reason}"


def _answers(result: dict, index: str) -> dict[str, str]:
    """{call: result}. A call without a result ended the program."""
    lines = result["programs"].get(index, {"lines": []})["lines"]
    if lines and lines[0].startswith("! "):
        return {"!": lines[0][2:]}
    return {call: answer.strip() for call, arrow, answer in (line.partition(" => ") for line in lines) if arrow}


def _compare(
    rounds: list[dict[str, str]], old_version: float, new_version: float
) -> tuple[str, int, list[tuple[str, str, str]]]:
    """Return why nothing was compared, or the number of cases and those that differ as (call, before, now)."""
    if reason := next((answers["!"] for answers in rounds if "!" in answers), ""):
        return reason, 0, []
    if len(rounds) < 3 or not all(rounds):
        return "they could not be run here", 0, []
    first, second, now = rounds
    cases, meaningful, differences = 0, 0, []
    for call, before in first.items():
        # Cases that are missing were not reached in time. What changes with every run proves nothing.
        if call not in now or second.get(call) != before or before == _NO_ANSWER:
            continue
        cases += 1
        meaningful += before != "threw because of null"
        left, right = (neutral(text, version) for text, version in ((before, old_version), (now[call], new_version)))
        if left != right:
            differences.append((call, before or "the program ended", now[call] or "the program ended"))
    return ("" if meaningful else "no call gave a result that can be compared"), cases, differences


def _shorten(before: str, now: str, length: int = 200) -> tuple[str, str]:
    """Cut long results, but keep the place where they start to differ."""
    same = len(posixpath.commonprefix([before, now]))
    start = max(0, same - length // 2) if max(len(before), len(now)) > length else 0

    def cut(text: str) -> str:
        end = start + length
        return f"{'...' if start else ''}{text[start:end]}{'...' if len(text) > end else ''}"

    return cut(before), cut(now)


def _problem(method: dict, cases: int, differences: list[tuple[str, str, str]]) -> dict:
    """Show different kinds of differences first, because the same one often appears many times."""
    kinds = {(before, now): (call, before, now) for call, before, now in reversed(differences)}
    shown = sorted(kinds.values(), key=differences.index)[:MAX_SHOWN]
    shown += [item for item in differences if item not in shown][: MAX_SHOWN - len(shown)]
    lines = [f"{call[:300]} before: {' | now: '.join(_shorten(before, now))}" for call, before, now in shown]
    text = (
        f"{name_of(method)} was changed in this upgrade and gives another result than the old version in "
        f"{len(differences)} of {cases} edge cases:"
    )
    return {
        "kind": "edge",
        "message": "\n".join([text, *lines]),
        "file": method["file"],
        "line": method["line"],
        "code": "",
        "count": len(differences),
    }
