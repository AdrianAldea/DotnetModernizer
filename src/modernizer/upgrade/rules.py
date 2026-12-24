"""The part of an upgrade that needs no judgement: project files, SDK pins, containers and pipelines.

Every function takes text and returns text, so each rule can be tested without files or tools.
"""

import posixpath
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from xml.sax.saxutils import quoteattr

from .frameworks import MONIKER, label, moniker, number, sdk_tag, version_of
from .names import read_names

PROJECT_SUFFIXES = {".csproj", ".vbproj", ".fsproj"}
MSBUILD_SUFFIXES = PROJECT_SUFFIXES | {".props", ".targets"}
_TEXT_SUFFIXES = {".yml", ".yaml", ".json", ".sh", ".ps1", ".cmd", ".bat", ".xml", ".pubxml", ".runsettings"}


@dataclass
class Edits:
    files: dict[str, str] = field(default_factory=dict)  # changed files only
    changes: list[dict] = field(default_factory=list)  # {"file", "text"}
    manual: list[dict] = field(default_factory=list)  # {"file", "text"}: things a person must decide

    def change(self, file: str, text: str) -> None:
        if (entry := {"file": file, "text": text}) not in self.changes:
            self.changes.append(entry)

    def note(self, file: str, text: str) -> None:
        if (entry := {"file": file, "text": text}) not in self.manual:
            self.manual.append(entry)


def is_project(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in PROJECT_SUFFIXES


def is_msbuild(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in MSBUILD_SUFFIXES


def is_relevant(path: str) -> bool:
    name = PurePosixPath(path)
    is_named = "dockerfile" in name.name.lower() or name.name in (".editorconfig", ".globalconfig")
    return name.suffix.lower() in MSBUILD_SUFFIXES | _TEXT_SUFFIXES | {".sln"} or is_named


def source_versions(files: dict[str, str]) -> dict[str, list[float]]:
    """The modern .NET versions that each project or props file targets."""
    found = {}
    for path, text in files.items():
        if is_msbuild(path):
            elements = re.findall(r"<TargetFrameworks?\b[^>]*>(.*?)</TargetFrameworks?>", text, re.DOTALL)
            versions = {version_of(match) for element in elements for match in MONIKER.finditer(element)}
            if versions:
                found[path] = sorted(versions)
    return found


def outside_references(files: dict[str, str]) -> list[str]:
    """Projects that refer to another project outside the chosen folder, which cannot be built alone."""
    found = []
    for path, text in files.items():
        if is_project(path):
            for reference in re.findall(r'<ProjectReference\b[^>]*\bInclude\s*=\s*"([^"$]+)"', text):
                target = posixpath.normpath(posixpath.join(posixpath.dirname(path), reference.replace("\\", "/")))
                if target.startswith("../"):
                    found.append(f"{path} refers to {target}")
    return found


def correct_spelling(files: dict[str, str], paths: list[str]) -> dict[str, str]:
    """Windows finds order.csproj under the name Order.csproj, but Linux does not. Return the changed files."""
    actual = {path.lower(): path for path in paths}
    changed = {}
    for path, text in files.items():
        suffix = PurePosixPath(path).suffix.lower()
        folder = posixpath.dirname(path)

        def replace(match: re.Match, folder: str = folder) -> str:
            reference = match["path"] or match["hint"]
            wanted = posixpath.normpath(posixpath.join(folder, reference.replace("\\", "/")))
            found = actual.get(wanted.lower(), wanted)
            return match[0] if found == wanted else match[0].replace(reference, _spelled_like(reference, found))

        if suffix in MSBUILD_SUFFIXES:
            updated = _FILE_REFERENCE.sub(replace, text)
        elif suffix == ".sln":
            updated = re.sub(r'"(?P<path>[^"]+\.(?:cs|vb|fs)proj)(?P<hint>)"', replace, text)
        else:
            continue
        if updated != text:
            changed[path] = updated
    return changed


_FILE_REFERENCE = re.compile(
    r"<(?:ProjectReference|Compile|EmbeddedResource|Content|None|Import)\b[^>]*?"
    r'\b(?:Include|Update|Remove|Project)\s*=\s*"(?P<path>[^"$*;]+)"|<HintPath>(?P<hint>[^<$]+)</HintPath>'
)


def _spelled_like(reference: str, actual: str) -> str:
    """Take over the spelling of the last parts, and keep separators and `..`."""
    parts, names = re.split(r"([\\/])", reference), actual.split("/")
    for index in range(len(parts) - 1, -1, -2):
        if parts[index] in ("", ".", "..") or not names:
            break
        parts[index] = names.pop()
    return "".join(parts)


def apply(files: dict[str, str], source: float, target: int) -> Edits:
    """`source` is the oldest version in the solution."""
    edits = Edits()
    for path, text in files.items():
        name = PurePosixPath(path)
        updated = text
        if name.suffix.lower() in MSBUILD_SUFFIXES:
            updated = _msbuild(path, updated, source, target, edits)
        elif name.name.lower() == "global.json":
            updated = _global_json(path, updated, target, edits)
        elif "dockerfile" in name.name.lower():
            updated = _dockerfile(path, updated, source, target, edits)
        elif name.suffix.lower() in (".yml", ".yaml"):
            updated = _pipeline(path, _images(path, updated, target, edits), target, edits)
        if updated != text:
            edits.files[path] = updated
        for match in MONIKER.finditer(updated):
            if version_of(match) < target:
                edits.note(path, f"Still mentions {match[0]}. Check whether it should be {moniker(target)}.")
    return edits


def _msbuild(path: str, text: str, source: float, target: int, edits: Edits) -> str:
    if source < 3:
        text = _shared_framework(path, text, edits)

    def replace(match: re.Match) -> str:
        if version_of(match) >= target:
            return match[0]
        edits.change(path, f"{match[0]} becomes {moniker(target)}{match['platform'] or ''}")
        return f"{moniker(target)}{match['platform'] or ''}"

    text = MONIKER.sub(replace, text)

    def unique(match: re.Match) -> str:  # net6.0;net8.0 would otherwise become net10.0;net10.0
        return match[1] + ";".join(dict.fromkeys(match[2].split(";"))) + match[3]

    text = re.sub(r"(<TargetFrameworks\b[^>]*>)([^<]*)(</TargetFrameworks>)", unique, text)

    if target >= 8:  # .NET 8 stopped accepting runtime identifiers of one specific OS version
        for old, new in ((r"win(?:7|8|81|10)", "win"), (r"(?:ubuntu|debian|centos|rhel|fedora)(?:\.\d+)+", "linux")):
            pattern = rf"(?<![\w.-]){old}(-(?:x64|x86|arm64|arm)\b)"
            for match in re.finditer(pattern, text):
                edits.change(path, f"Runtime identifier {match[0]} becomes {new}{match[1]}")
            text = re.sub(pattern, rf"{new}\1", text)

    if match := re.search(r"<LangVersion>\s*([\d.]+)\s*</LangVersion>", text):
        edits.note(path, f"C# is pinned to version {match[1]}. Remove LangVersion to use the default of the new SDK.")
    if target >= 9 and "EnableUnsafeBinaryFormatterSerialization" in text:
        edits.note(
            path, "EnableUnsafeBinaryFormatterSerialization has no effect since .NET 9: the formatter always throws."
        )
    return text


_PART_OF_DOTNET = {name.lower() for name in read_names("dotnet-packages.txt")}
_PART_OF_ASPNETCORE = {name.lower() for name in read_names("aspnetcore-packages.txt")}


def is_part_of_dotnet(package: str) -> bool:
    return package.lower() in _PART_OF_DOTNET


def _shared_framework(path: str, text: str, edits: Edits) -> str:
    """Until .NET Core 2.2, ASP.NET Core came as packages. Since 3.0 it is installed with .NET."""
    is_only_standard = "netstandard" in text and not MONIKER.search(text)
    if is_only_standard:  # these packages still work for a .NET Standard library
        return text
    uses_aspnetcore = False

    def remove(match: re.Match) -> str:
        nonlocal uses_aspnetcore
        name = match["name"]
        if match["tag"] == "DotNetCliToolReference":
            edits.change(path, f"{name} is removed. Such tools are installed with `dotnet tool install` now")
            return ""
        if name.lower() in _PART_OF_ASPNETCORE:
            uses_aspnetcore = True
            edits.change(path, f"The package {name} is part of ASP.NET Core now")
            if name == "Microsoft.AspNetCore.All":
                edits.note(path, f"{name} also contained Entity Framework Core, Redis and Azure. Add what you use.")
            return ""
        if is_part_of_dotnet(name):
            edits.change(path, f"The package {name} is part of .NET now")
            return ""
        return match[0]

    element = (
        r'[ \t]*<(?P<tag>PackageReference|DotNetCliToolReference)\b[^>]*?\bInclude\s*=\s*"(?P<name>[^"]+)"'
        r"[^>]*?(?:/>|>.*?</(?P=tag)>)[ \t]*\n?"
    )
    text = re.sub(element, remove, text, flags=re.DOTALL)
    text = re.sub(r"[ \t]*<RuntimeFrameworkVersion>[^<]*</RuntimeFrameworkVersion>[ \t]*\n?", "", text)
    if uses_aspnetcore and "Microsoft.NET.Sdk.Web" not in text and "FrameworkReference" not in text:
        reference = '  <ItemGroup>\n    <FrameworkReference Include="Microsoft.AspNetCore.App" />\n  </ItemGroup>\n\n'
        text = re.sub(r"</Project>\s*$", lambda match: reference + match[0], text)
        edits.change(path, "Refers to the ASP.NET Core framework instead of its packages")
    return re.sub(r"[ \t]*<ItemGroup>\s*</ItemGroup>[ \t]*\n?(?:[ \t]*\n)?", "", text)


def _global_json(path: str, text: str, target: int, edits: Edits) -> str:
    match = re.search(r'("sdk"\s*:\s*\{[^}]*?"version"\s*:\s*")(\d+)\.[^"]*(")', text)
    if not match or int(match[2]) >= target:
        return text
    edits.change(path, f"SDK version becomes {target}.0.100")
    policy = re.search(r'"rollForward"\s*:\s*"(\w+)"', text)
    if policy is None or policy[1] in ("disable", "patch", "latestPatch"):
        edits.note(
            path, f"Only SDK {target}.0.1xx is accepted. Change rollForward if you install a newer feature band."
        )
    return text[: match.start()] + f"{match[1]}{target}.0.100{match[3]}" + text[match.end() :]


_IMAGE = re.compile(
    r"mcr\.microsoft\.com/dotnet/(?:core/)?(?P<kind>sdk|aspnet|runtime-deps|runtime)"
    r":(?P<major>\d+)\.\d+(?:\.\d+)?(?P<suffix>-[\w.\-]+)?"
)


# Names on Docker Hub, from before Microsoft had its own registry.
_OLD_IMAGE = re.compile(r"(?<![\w./-])microsoft/(?P<name>dotnet|aspnetcore-build|aspnetcore):(?P<tag>\d[\w.\-]*)")


def _new_image_name(match: re.Match) -> str:
    kinds = {"aspnetcore-build": "sdk", "aspnetcore": "aspnet"}
    in_tag = re.search(r"aspnetcore-runtime|runtime-deps|runtime|sdk", match["tag"])
    kind = kinds.get(match["name"]) or (in_tag[0] if in_tag else "sdk").replace("aspnetcore-runtime", "aspnet")
    version = re.match(r"\d+(\.\d+)?", match["tag"])[0]
    distribution = "-alpine" if "alpine" in match["tag"] else ""
    return f"mcr.microsoft.com/dotnet/{kind}:{version if '.' in version else version + '.0'}{distribution}"


def _image_suffix(suffix: str) -> tuple[str, bool]:
    """Drop pinned distributions, which do not exist for newer versions. Returns (suffix, is certain)."""
    arch = next((item for item in ("-amd64", "-arm64v8", "-arm32v7") if suffix.endswith(item)), "")
    base = suffix.removesuffix(arch)
    if re.fullmatch(r"-alpine[\d.]*", base):
        return "-alpine" + arch, True
    if re.fullmatch(r"(-(jessie|stretch|buster|bullseye|bookworm|bionic|focal|jammy|noble)(-slim)?)?", base):
        return arch, True
    return suffix, False


def _images(path: str, text: str, target: int, edits: Edits) -> str:
    def replace(match: re.Match) -> str:
        if int(match["major"]) >= target:
            return match[0]
        suffix, is_certain = _image_suffix(match["suffix"] or "")
        image = f"mcr.microsoft.com/dotnet/{match['kind']}:{sdk_tag(target)}{suffix}"
        edits.change(path, f"Image {match[0].rpartition('/')[2]} becomes {image.rpartition('/')[2]}")
        if not is_certain:
            edits.note(path, f"Check that the image {image} exists.")
        return image

    return _IMAGE.sub(replace, _OLD_IMAGE.sub(_new_image_name, text))


def _sdk_image(target: int) -> str:
    return f"mcr.microsoft.com/dotnet/sdk:{sdk_tag(target)}"


def _dockerfile(path: str, text: str, source: int, target: int, edits: Edits) -> str:
    if "dotnet/framework/" in text:
        edits.note(path, f"It uses an image of .NET Framework. Start again from {_sdk_image(target)}, which is Linux.")
    updated = _images(path, text, target, edits)
    if updated == text:
        return text
    configures_port = re.search(r"ASPNETCORE_(URLS|HTTP_PORTS)|ASPNETCORE_HTTPS_PORTS", text)
    web_stages = list(re.finditer(r"^FROM\s+\S*dotnet/aspnet:\S+.*$", updated, re.MULTILINE | re.IGNORECASE))
    if source < 8 <= target and web_stages and not configures_port:
        # Containers used to listen on port 80. Keep that, so that nothing around the container must change.
        end = web_stages[-1].end()
        updated = updated[:end] + "\nENV ASPNETCORE_HTTP_PORTS=80" + updated[end:]
        edits.change(path, "Keeps port 80. Since .NET 8 the default inside containers is 8080")
    if source < 10 <= target and re.search(r"\bapt(-get)?\s+install\b", text):
        edits.note(
            path, "Default images are based on Ubuntu instead of Debian since .NET 10. Check the installed packages."
        )
    return updated


def _pipeline(path: str, text: str, target: int, edits: Edits) -> str:
    """Update actions/setup-dotnet and the Azure DevOps tasks UseDotNet and DotNetCoreInstaller."""
    if match := re.search(r"\b(VSBuild@\d|MSBuild@\d|setup-msbuild|nuget restore|NuGetCommand@\d|VSTest@\d)", text):
        edits.note(path, f"It uses {match[1]}. SDK-style projects need only `dotnet build` and `dotnet test`.")
    lines, block_indent, azure_until = text.split("\n"), None, -1
    for index, line in enumerate(lines):
        indent = len(line) - len(line.lstrip())
        if block_indent is not None and line.strip() and indent <= block_indent:
            block_indent = None
        if re.search(r"(UseDotNet|DotNetCoreInstaller)@\d", line):
            azure_until = index + 10
        is_setting = re.match(r"\s*(?:-\s+)?dotnet-version\s*:", line)
        if is_setting and not re.search(r"\d", line):
            block_indent = indent
        is_azure = index <= azure_until and re.match(r"\s*version\s*:", line)
        if not (is_setting or is_azure or block_indent is not None):
            continue

        def replace(match: re.Match) -> str:
            if not 1 <= int(match[1]) < target:
                return match[0]
            edits.change(path, f"SDK {match[0]} becomes {target}.0.x")
            return f"{target}.0.x"

        lines[index] = re.sub(r"(?<![\w.@])(\d+)\.(?:\d+|x)(?:\.(?:\d+|x))?(?![\w.])", replace, line)
    return "\n".join(lines)


_PACKAGE = re.compile(r"<(?P<tag>PackageReference|PackageVersion|GlobalPackageReference)\b(?P<attributes>[^>]*?)/?>")
# These follow the .NET version. A newer runtime with an older one of these often fails at run time.
_ALIGNED = (
    "Microsoft.AspNetCore.",
    "Microsoft.EntityFrameworkCore",
    "Microsoft.Extensions.",
    "Microsoft.Data.Sqlite",
    "Npgsql.EntityFrameworkCore.",
    "Pomelo.EntityFrameworkCore.",
    "Microsoft.VisualStudio.Web.CodeGeneration.",
    "System.",
)
_NOT_ALIGNED = ("System.IO.Abstractions", "System.Linq.Dynamic.Core")  # not made by Microsoft


@dataclass(frozen=True)
class Package:
    id: str
    version: str
    file: str
    start: int  # where the version text is
    end: int


def packages(files: dict[str, str]) -> list[Package]:
    found = []
    for path, text in files.items():
        if not is_msbuild(path):
            continue
        for match in _PACKAGE.finditer(text):
            name = re.search(r'\b(?:Include|Update)\s*=\s*"([^"]+)"', match["attributes"])
            version = re.search(r'\bVersion\s*=\s*"([^"]+)"', match["attributes"])
            start = match.start("attributes")
            if not version and not match[0].endswith("/>"):  # <PackageReference><Version>1.0</Version>
                close = text.find(f"</{match['tag']}>", match.end())
                version = re.compile(r"<Version>\s*([^<]+?)\s*</Version>").search(text, match.end(), max(close, 0))
                start = 0
            if name and version:
                found.append(Package(name[1], version[1], path, start + version.start(1), start + version.end(1)))
    return found


def follows_framework(package: Package, target: int) -> bool:
    leading = re.match(r"\[?(\d+)\.", package.version)
    is_aligned = package.id.startswith(_ALIGNED) and not package.id.startswith(_NOT_ALIGNED)
    if not leading or not is_aligned or (package.id.lower() in _PART_OF_ASPNETCORE and int(leading[1]) < 3):
        return False
    return 1 <= int(leading[1]) < target


def newest(versions: list[str], wanted_major: int) -> str | None:
    """The newest stable version of one major."""
    stable = [version for version in versions if re.fullmatch(rf"{wanted_major}(\.\d+){{1,3}}", version)]
    return max(stable, key=lambda version: [int(part) for part in version.split(".")], default=None)


def set_versions(files: dict[str, str], wanted: dict[str, str]) -> dict[str, str]:
    """Change package versions in place and return the changed files. Ids are compared without case."""
    wanted = {name.lower(): version for name, version in wanted.items()}
    changed = {}
    for package in sorted(packages(files), key=lambda item: item.start, reverse=True):
        version = wanted.get(package.id.lower())
        if version and version != package.version:
            text = changed.get(package.file, files[package.file])
            changed[package.file] = text[: package.start] + version + text[package.end :]
    return changed


def add_packages(files: dict[str, str], project: str, packages: dict[str, str], condition: str = "") -> dict[str, str]:
    """Reference `packages`, given as {id: version}, and return the changed files."""
    if not packages:
        return {}
    central = _central_versions(files, project)
    changed = {}
    if central:
        known = {package.id.lower() for package in packages_of(files, central)}
        entries = [
            f'    <PackageVersion Include="{name}" Version="{version}" />'
            for name, version in packages.items()
            if name.lower() not in known
        ]
        changed[central] = _add_items(files[central], entries, "")
    versions = {name: "" if central else f' Version="{version}"' for name, version in packages.items()}
    entries = [f'    <PackageReference Include="{name}"{version} />' for name, version in versions.items()]
    return changed | {project: _add_items(files[project], entries, condition)}


def packages_of(files: dict[str, str], path: str) -> list[Package]:
    return packages({path: files[path]})


def _central_versions(files: dict[str, str], project: str) -> str:
    """The Directory.Packages.props that applies to a project, if the solution manages versions in one place."""
    folder = posixpath.dirname(project)
    while True:
        path = posixpath.join(folder, "Directory.Packages.props")
        if re.search(r"<ManagePackageVersionsCentrally>\s*true", files.get(path, ""), re.IGNORECASE):
            return path
        if not folder:
            return ""
        folder = posixpath.dirname(folder)


def _add_items(text: str, lines: list[str], condition: str) -> str:
    if not lines:
        return text
    start = f"  <ItemGroup Condition={quoteattr(condition)}>" if condition else "  <ItemGroup>"
    block = "\n".join([start, *lines, "  </ItemGroup>"])
    return re.sub(r"\n*</Project>\s*$", lambda match: f"\n\n{block}\n\n</Project>\n", text)


def is_exact_version_check(line: str, target: int) -> bool:
    """`#if NET6_0` is only true for .NET 6, unlike `#if NET6_0_OR_GREATER`."""
    if not re.match(r"\s*#\s*(if|elif)\b", line):
        return False
    if re.search(r"\b(NETFRAMEWORK|NET[234]\d{1,2})\b", line):
        return True
    symbols = re.findall(r"\bNET(?:COREAPP)?(\d+_\d)\b", line)
    return any(number(symbol.replace("_", ".")) < target for symbol in symbols)


def describe_path(source: float, target: int) -> str:
    return f"{label(source)} to {label(target)}"
