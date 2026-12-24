"""Plans how a .NET Framework solution moves to modern .NET.

Two versions of every project file are written: one that still targets .NET Framework, so that the old
behavior can be recorded, and one for the new version. Both have the same format, so whatever differs
between them comes from .NET itself and not from the conversion.
"""

import posixpath
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from . import classic, rules
from .frameworks import LEGACY_MONIKER, MONIKER, moniker

_ANALYZER_SETTINGS = (".editorconfig", ".globalconfig")
Lookup = Callable[[str], Awaitable[list[str] | None]]

# Used when NuGet cannot be asked. Most packages that were part of .NET Framework follow the .NET version.
_KNOWN_VERSIONS = {
    "EntityFramework": "6.5.1",
    "Microsoft.NET.Test.Sdk": "17.14.1",
    "MSTest.TestAdapter": "3.11.0",
    "MSTest.TestFramework": "3.11.0",
    "NUnit3TestAdapter": "5.0.0",
    "System.Data.SqlClient": "4.9.0",
    "xunit.runner.visualstudio": "2.8.2",
}
_WCF = {8: "8.1.2", 9: "8.1.2", 10: "10.0.652802"}


@dataclass
class Plan:
    baseline: dict[str, str | None] = field(default_factory=dict)  # None: the file is deleted
    target: dict[str, str | None] = field(default_factory=dict)
    projects: list[str] = field(default_factory=list)  # everything that is built
    tests: list[str] = field(default_factory=list)
    programs: list[str] = field(default_factory=list)  # console programs
    changes: list[dict] = field(default_factory=list)
    manual: list[dict] = field(default_factory=list)

    def note(self, file: str, text: str) -> None:
        self.manual.append({"file": file, "text": text})


def _suffix(path: str) -> str:
    return PurePosixPath(path).suffix.lower()


def _elements(text: str) -> list[str]:
    return re.findall(r"<TargetFrameworks?\b[^>]*>([^<]*)</TargetFrameworks?>", text)


def framework_of(path: str, texts: dict[str, str]) -> str:
    """The target framework(s) of an SDK-style project, also when a Directory.Build.props sets them."""
    folder = posixpath.dirname(path)
    candidates = [path]
    while True:
        candidates += [posixpath.join(folder, "Directory.Build.props")]
        if not folder:
            break
        folder = posixpath.dirname(folder)
    for candidate in candidates:
        if found := _elements(texts.get(candidate, "")):
            return found[-1]
    return ""


def is_legacy(path: str, texts: dict[str, str]) -> bool:
    """Does this project run on .NET Framework only?"""
    if classic.is_classic(texts[path]) or classic.is_prehistoric(texts[path]):
        return True
    framework = framework_of(path, texts)
    return bool(LEGACY_MONIKER.search(framework)) and not MONIKER.search(framework) and "netstandard" not in framework


def legacy_projects(texts: dict[str, str]) -> list[str]:
    return [path for path in texts if _suffix(path) in rules.PROJECT_SUFFIXES and is_legacy(path, texts)]


async def plan(
    texts: dict[str, str], paths: list[str], read: Callable[[str], str], target: int, lookup: Lookup
) -> Plan:
    """`texts` are project files and other build files, and `paths` are all files of the solution."""
    result = Plan()
    projects = legacy_projects(texts)
    left = {path: reason for path in projects if (reason := _reason_to_leave(path, texts[path]))}
    twins = _older_twins([path for path in projects if path not in left], texts)
    for path, reason in (left | twins).items():
        result.note(path, f"This project was not converted. {reason}")
    moving = [path for path in projects if path not in left | twins]
    if not moving:
        return result

    references = references_of(texts)
    shared = reachable(left, references)
    converted = {path: _convert(path, texts, paths, read) for path in moving}
    windows = {
        path for path in moving if any(converted[item].is_windows for item in reachable([path], references) | {path}
                                       if item in converted)
    }  # fmt: skip
    versions = _Versions(target, lookup)
    for path, project in converted.items():
        if classic.is_classic(texts[path]) and _enforces_analyzers(path, texts):
            project.properties.append(("EnableNETAnalyzers", "false"))
            project.notes.append("Your .editorconfig turns code analysis into errors, which old projects never ran.")
        code = "\n".join(read(source) for source in project.sources)
        wanted = classic.needed_packages(code, path in windows)
        wanted = {name: await versions.of(name) for name in wanted if name not in project.packages}
        for name, values in project.packages.items():
            if values.get("Version") == "":
                values["Version"] = await versions.of(name)
        if project.has_images:
            project.resources_version = await versions.of(classic.RESOURCES)
        framework = f"{moniker(target)}{'-windows' if path in windows else ''}"
        if classic.is_classic(texts[path]):
            await _write_classic(result, project, framework, path in shared, wanted, versions)
        else:
            _retarget(result, texts, project, framework, path in shared, wanted)
        for name, version in wanted.items():
            result.changes.append({"file": path, "text": f"{name} {version} replaces a part of .NET Framework"})
        if path in shared:
            text = "It targets both versions, because a project that stays on .NET Framework uses it"
            result.changes.append({"file": path, "text": text})
        for source in project.sources:
            result.manual += classic.missing_technologies(source, read(source))
        result.projects.append(path)
        if project.is_test:
            result.tests.append(path)
        elif ("OutputType", "Exe") in project.properties and path not in windows:
            result.programs.append(path)
    return result


def _older_twins(projects: list[str], texts: dict[str, str]) -> dict[str, str]:
    """Libraries used to have one project file per framework version in the same folder. One is enough now."""
    folders: dict[str, list[str]] = {}
    for path in projects:
        if classic.is_classic(texts[path]):
            folders.setdefault(posixpath.dirname(path), []).append(path)
    uses = Counter(item for path in projects for item in classic.referenced_projects(path, texts[path]))
    left = {}
    for twins in folders.values():
        main = max(twins, key=lambda path: classic.preference(path, texts[path], uses[path]))
        reason = f"It shares its folder with {PurePosixPath(main).name}, which was converted instead."
        left |= {path: reason for path in twins if path != main}
    return left


def _enforces_analyzers(path: str, texts: dict[str, str]) -> bool:
    """Only SDK-style projects run the analyzers of .NET, so an old project may contain hundreds of findings."""
    folders = [folder.as_posix() for folder in PurePosixPath(path).parents]
    names = [name if folder == "." else f"{folder}/{name}" for folder in folders for name in _ANALYZER_SETTINGS]
    pattern = r"^\s*(dotnet_analyzer_diagnostic|dotnet_diagnostic\.CA)[^=]*=\s*error"
    return any(re.search(pattern, texts.get(name, ""), re.MULTILINE | re.IGNORECASE) for name in names)


def _reason_to_leave(path: str, text: str) -> str:
    if classic.is_prehistoric(text):
        return "Its format is older than Visual Studio 2005. Open it once in Visual Studio 2010, which converts it."
    if classic.is_classic(text):
        if _suffix(path) != ".csproj":
            return "Only C# project files are converted."
        return classic.left_behind(text)
    if "Microsoft.NET.Sdk.Web" in text:
        return "It is ASP.NET Core on .NET Framework. Move it to .NET Core 2.1 first, which has the same API."
    return ""


def references_of(texts: dict[str, str]) -> dict[str, list[str]]:
    """The projects that each project refers to directly."""
    return {
        path: classic.referenced_projects(path, text)
        for path, text in texts.items()
        if _suffix(path) in rules.PROJECT_SUFFIXES
    }


def reachable(start: Iterable[str], references: dict[str, list[str]]) -> set[str]:
    """All projects that the given ones use, directly or through others."""
    found, waiting = set(), [item for path in start for item in references.get(path, [])]
    while waiting:
        path = waiting.pop()
        if path not in found:
            found.add(path)
            waiting += references.get(path, [])
    return found


def _convert(path: str, texts: dict[str, str], paths: list[str], read) -> classic.Converted:
    text = texts[path]
    if classic.is_classic(text):
        return classic.convert(path, text, paths, read)
    folder = posixpath.dirname(path)
    inside = f"{folder}/" if folder else ""
    project = classic.Converted(path, framework_of(path, texts))
    project.sources = [item for item in paths if item.startswith(inside) and item.endswith(".cs")]
    project.is_windows = bool(re.search(r"<(UseWPF|UseWindowsForms)>\s*true", text, re.IGNORECASE))
    project.is_test = "Microsoft.NET.Test.Sdk" in text
    project.packages = {item.id: {"Version": item.version} for item in rules.packages({path: text})}
    if re.search(r"<OutputType>\s*Exe\s*<", text, re.IGNORECASE):
        project.properties = [("OutputType", "Exe")]
    return project


class _Versions:
    """Picks versions for packages that a project does not have yet."""

    def __init__(self, target: int, lookup: Lookup) -> None:
        self._target, self._lookup = target, lookup
        self._known: dict[str, str] = {}

    async def of(self, name: str) -> str:
        if name not in self._known:
            available = await self._lookup(name) or []
            stable = [int(match[1]) for version in available if (match := re.fullmatch(r"(\d+)(\.\d+)+", version))]
            if name in _KNOWN_VERSIONS:  # stay in the major version that is known to fit
                wanted = int(_KNOWN_VERSIONS[name].split(".")[0])
            else:
                wanted = max((item for item in stable if item <= self._target), default=self._target)
            self._known[name] = rules.newest(available, wanted) or self._fallback(name)
        return self._known[name]

    def _fallback(self, name: str) -> str:
        if name.startswith("System.ServiceModel."):
            return _WCF.get(self._target, _WCF[10])
        return _KNOWN_VERSIONS.get(name, f"{self._target}.0.0")


async def _write_classic(
    result: Plan, project: classic.Converted, framework: str, is_shared: bool, wanted: dict[str, str], versions
) -> None:
    path = project.path
    result.baseline[path] = project.write([project.baseline], {})
    result.changes.append({"file": path, "text": f"The project file has the SDK style now, and {project.framework} "
                                                 f"becomes {framework}"})  # fmt: skip
    config = posixpath.join(posixpath.dirname(path), "packages.config")
    if project.packages and not is_shared:
        for name in [name for name in project.packages if rules.is_part_of_dotnet(name)]:
            del project.packages[name]
            result.changes.append({"file": path, "text": f"The package {name} is part of .NET now"})
    for name in project.packages:
        if name == "EntityFramework" and re.match(r"[1-5]\.|6\.[0-2]\.", project.packages[name]["Version"]):
            project.packages[name]["Version"] = await versions.of(name)
            result.changes.append(
                {"file": path, "text": f"{name} becomes {await versions.of(name)}, which runs on .NET"}
            )
    frameworks = [project.framework, framework] if is_shared else [framework]
    result.target[path] = project.write(frameworks, wanted)
    for text in project.notes:
        result.note(path, text)
    if project.has_package_list:
        result.baseline[config] = result.target[config] = None
        result.changes.append({"file": config, "text": "Its packages are part of the project file now"})


def _retarget(
    result: Plan, texts: dict[str, str], project: classic.Converted, framework: str, is_shared: bool, wanted
) -> None:
    """An SDK-style project needs a new target framework, and packages instead of old assemblies."""
    path = project.path
    text = texts[path]
    old = project.framework.split(";")[-1].strip()
    frameworks = f"{old};{framework}" if is_shared else framework
    name = "TargetFrameworks" if is_shared else "TargetFramework"
    element = f"<{name}>{frameworks}</{name}>"
    if _elements(text):
        text = re.sub(r"<TargetFrameworks?\b[^>]*>[^<]*</TargetFrameworks?>", element, text, count=1)
    else:  # it was set for several projects in Directory.Build.props
        text = re.sub(r"(<PropertyGroup>)", rf"\1\n    {element}", text, count=1)
    if not is_shared:
        text = re.sub(r'[ \t]*<Reference\s+Include="[^"]+"\s*/>\n?', "", text)
        text = re.sub(r"[ \t]*<ItemGroup>\s*</ItemGroup>\n?", "", text)
    condition = f"'$(TargetFramework)' != '{old}'" if is_shared else ""
    result.target |= rules.add_packages(texts | result.target | {path: text}, path, wanted, condition)
    result.target.setdefault(path, text)
    result.changes.append({"file": path, "text": f"{old} becomes {framework}"})
