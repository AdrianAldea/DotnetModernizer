"""Turns the long project files of .NET Framework into the short SDK style.

The old format lists every source file, reference and default value. The SDK style assumes sensible
defaults, so only the differences are written. Nothing is dropped silently: whatever has no equivalent
becomes a note for a person.
"""

import posixpath
import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import PurePosixPath
from xml.sax.saxutils import quoteattr

from .names import read_names
from .rules import is_project

_OLD_PROJECT = re.compile(r"<Project\b(?![^>]*\bSdk\s*=)[^>]*>")
# File systems and package names ignore the difference between System.XML and System.Xml, but Linux does not.
_ASSEMBLIES = {name.lower(): name for name in read_names("framework-assemblies.txt")}
_WINDOWS_FORMS, _WPF = "System.Windows.Forms", "PresentationFramework"
_WPF_TYPE = "{60dc8134-eba5-43b8-bcc9-bb4bc16c2548}"

# Kinds of projects that cannot move by changing the project file.
_LEFT_BEHIND = {
    "{349c5851-65df-11da-9384-00065b846f21}": "It is an ASP.NET application (System.Web). ASP.NET Core is a "
    "different framework, so controllers, views and startup code must be ported.",
    "{e24c65dc-7377-472b-9aba-bc803b73c61a}": "It is an ASP.NET web site (System.Web), which must be ported.",
    "{14822709-b5a1-4724-98ca-57a101d1b079}": "It uses Windows Workflow Foundation, which .NET does not include.",
    "{baa0c2d2-18e2-41b9-852f-f413020caa33}": "It is an Office add-in (VSTO), which needs .NET Framework.",
    "{c1cddadd-2546-481f-9697-4ea41081f2fc}": "It is an Office or SharePoint app, which needs .NET Framework.",
    "{efba0ad7-5a72-4c68-af49-83d382785dcf}": "It is a Xamarin app for Android, which moves to .NET for Android.",
    "{feacfbd2-3405-455c-9665-78fe426c6842}": "It is a Xamarin app for iOS, which moves to .NET for iOS.",
    "{6bc8ed88-2882-458c-8e55-dfd12b67127b}": "It is a MonoTouch app for iOS, which moves to .NET for iOS.",
    "{bc8a1ffa-bee3-4634-8014-f334798102b3}": "It is a Windows Store app, which moves to the Windows App SDK.",
    "{a5a43c5b-de2a-4c0c-9213-0a381af9435a}": "It is a Universal Windows app, which moves to the Windows App SDK.",
    "{6d335f3a-9d43-41b4-9d22-f6f17c4be596}": "It is an XNA game, which can move to MonoGame.",
    "{a1591282-1198-4647-a2b1-27e5ff5f6f3b}": "It is a Silverlight application, which has no successor in .NET.",
}

# Properties that mean the same in both formats. Everything else is a default or belongs to old tools.
_KEPT = (
    "OutputType", "RootNamespace", "AssemblyName", "StartupObject", "ApplicationIcon", "ApplicationManifest",
    "AllowUnsafeBlocks", "CheckForOverflowUnderflow", "LangVersion", "Nullable", "NoWarn", "WarningsAsErrors",
    "TreatWarningsAsErrors", "SignAssembly", "AssemblyOriginatorKeyFile", "DelaySign",
    "NeutralLanguage",
)  # fmt: skip
_DEFAULTS = {"OutputType": "library", "TreatWarningsAsErrors": "false", "NoWarn": ""}
_SWITCHES = {"AllowUnsafeBlocks", "CheckForOverflowUnderflow", "SignAssembly", "DelaySign"}
_KNOWN_CONSTANTS = {"DEBUG", "TRACE", ""}
# The SDK references these for every .NET Framework project.
_IMPLICIT = {
    "mscorlib", "System", "System.Core", "System.Data", "System.Drawing",
    "System.IO.Compression.FileSystem", "System.Numerics", "System.Runtime.Serialization", "System.Xml",
    "System.Xml.Linq",
}  # fmt: skip
_TEST_FRAMEWORKS = {
    "MSTest.TestFramework": "MSTest.TestAdapter",
    "NUnit": "NUnit3TestAdapter",
    "xunit": "xunit.runner.visualstudio",
    "xunit.core": "xunit.runner.visualstudio",
}
RESOURCES = "System.Resources.Extensions"
_MSTEST_V1 = "Microsoft.VisualStudio.QualityTools.UnitTestFramework"
_STANDARD_IMPORTS = re.compile(
    r"Microsoft\.(CSharp|Common|WinFX|TestTools|WebApplication|NET\.Sdk)[\w.]*\.(targets|props)$|nuget\.targets$",
    re.IGNORECASE,
)


@dataclass
class Item:
    """An element of an item group, such as <None Update="a.txt" CopyToOutputDirectory="Always" />."""

    tag: str
    attributes: dict[str, str]


@dataclass
class Converted:
    """A project without a target framework, so that it can be written for the old and the new one."""

    path: str
    framework: str  # as it was, such as net472
    properties: list[tuple[str, str]] = field(default_factory=list)
    conditional: list[tuple[str, list[tuple[str, str]]]] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    old_references: list[str] = field(default_factory=list)  # assemblies that only .NET Framework has
    packages: dict[str, dict[str, str]] = field(default_factory=dict)  # {id: attributes without Include}
    projects: list[str] = field(default_factory=list)  # paths of referenced projects
    extra: list[str] = field(default_factory=list)  # XML of targets and imports
    is_windows: bool = False
    is_test: bool = False
    has_package_list: bool = False  # packages.config
    has_images: bool = False  # in .resx files
    resources_version: str = ""  # of the package that reads images in .resx files
    sources: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def baseline(self) -> str:
        """The framework for recording the old behavior. Tools that run tests need at least 4.6.2."""
        is_recent = int(self.framework.removeprefix("net").ljust(3, "0")) >= 462
        return self.framework if is_recent or not self.is_test else "net48"

    def write(self, frameworks: list[str], new_packages: dict[str, str]) -> str:
        """`new_packages` replace assemblies of .NET Framework, so they are for the other versions only."""
        old = [item for item in frameworks if re.fullmatch(r"net\d+", item)]
        name = "TargetFramework" if len(frameworks) == 1 else "TargetFrameworks"
        lines = ['<Project Sdk="Microsoft.NET.Sdk">', "", "  <PropertyGroup>"]
        properties = [(name, ";".join(frameworks)), *self.properties]
        packages = dict(self.packages)
        if self.has_images and (old or not self.is_windows):  # Windows Desktop does this itself
            properties.append(("GenerateResourceUsePreserializedResources", "true"))
            packages.setdefault(RESOURCES, {"Version": self.resources_version})
        lines += [f"    <{key}>{_text(value)}</{key}>" for key, value in properties]
        lines += ["  </PropertyGroup>", ""]
        for condition, values in self.conditional:
            lines += [f"  <PropertyGroup Condition={quoteattr(condition)}>"]
            lines += [f"    <{key}>{_text(value)}</{key}>" for key, value in values]
            lines += ["  </PropertyGroup>", ""]

        packages = [Item("PackageReference", {"Include": name} | values) for name, values in packages.items()]
        projects = [Item("ProjectReference", {"Include": path.replace("/", "\\")}) for path in self.projects]
        groups = [("", self.items), ("", packages), ("", projects)]
        only_old = [Item("Reference", {"Include": name}) for name in self.old_references]
        only_new = [Item("PackageReference", {"Include": name, "Version": new_packages[name]}) for name in new_packages]
        if old and len(frameworks) == 1:
            groups.append(("", only_old))
        elif old:
            groups.append((f"'$(TargetFramework)' == '{old[0]}'", only_old))
            groups.append((f"'$(TargetFramework)' != '{old[0]}'", only_new))
        else:
            groups.append(("", only_new))
        for condition, items in groups:
            if items:
                lines += [f"  <ItemGroup Condition={quoteattr(condition)}>" if condition else "  <ItemGroup>"]
                lines += [f"    {_element(item)}" for item in items]
                lines += ["  </ItemGroup>", ""]
        for block in self.extra:
            lines += [*(f"  {line}" if line.strip() else "" for line in block.split("\n")), ""]
        return "\n".join([*lines, "</Project>", ""])


def _text(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _element(item: Item) -> str:
    return f"<{item.tag} {' '.join(f'{key}={quoteattr(value)}' for key, value in item.attributes.items())} />"


def is_prehistoric(text: str) -> bool:
    """Visual Studio .NET 2002 and 2003 had their own format, which MSBuild cannot read."""
    return "<VisualStudioProject" in text


def is_classic(text: str) -> bool:
    return bool(_OLD_PROJECT.search(text)) and "<Sdk " not in text and "Sdk=" not in text.split("<PropertyGroup", 1)[0]


def _parse(text: str) -> ElementTree.Element:
    root = ElementTree.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", text).strip())
    for element in root.iter():
        element.tag = element.tag.rpartition("}")[2]
    return root


def _join(folder: str, path: str) -> str:
    return posixpath.normpath(posixpath.join(folder, path.replace("\\", "/")))


def _type_ids(root: ElementTree.Element) -> set[str]:
    return set((root.findtext(".//ProjectTypeGuids") or "").lower().split(";"))


def left_behind(text: str) -> str:
    """Why this project cannot be converted, or an empty string."""
    root = _parse(text)
    for kind in _type_ids(root):
        if kind.strip() in _LEFT_BEHIND:
            return _LEFT_BEHIND[kind.strip()]
    identifier = root.findtext(".//TargetFrameworkIdentifier") or ".NETFramework"
    if identifier != ".NETFramework":
        return f"It is for {identifier}, not for .NET Framework."
    if any("WebApplication.targets" in element.get("Project", "") for element in root.iter("Import")):
        return _LEFT_BEHIND["{349c5851-65df-11da-9384-00065b846f21}"]
    return ""


def preference(path: str, text: str, uses: int) -> tuple:
    """Sorts projects that share a folder. `uses` counts the projects that refer to this one."""
    root = _parse(text)
    is_portable = (root.findtext(".//TargetFrameworkProfile") or "").startswith("Profile")
    version = re.findall(r"\d+", root.findtext(".//TargetFrameworkVersion") or "v4.0")
    return not is_portable, [int(part) for part in version], uses, -len(path)


def referenced_projects(path: str, text: str) -> list[str]:
    folder = posixpath.dirname(path)
    found = re.findall(r'<ProjectReference\b[^>]*\bInclude\s*=\s*"([^"$]+)"', text)
    return [_join(folder, reference) for reference in found]


def convert(path: str, text: str, paths: list[str], read: Callable[[str], str]) -> Converted:
    """`paths` are all files of the solution, and `read` returns the text of one."""
    root, folder = _parse(text), posixpath.dirname(path)
    version = (root.findtext(".//TargetFrameworkVersion") or "v4.0").lstrip("v").replace(".", "")
    result = Converted(path, f"net{version}")
    result.projects = [reference.get("Include", "").replace("\\", "/") for reference in root.iter("ProjectReference")]
    inside = _own_files(path, paths)
    _sources(root, folder, inside, set(paths), result)
    _packages(root, folder, set(paths), read, result)
    _references(root, folder, set(paths), result)
    _content(root, folder, inside, read, result)
    _properties(root, path, read, result)
    _targets(root, folder, set(paths), result)
    return result


def _own_files(path: str, paths: list[str]) -> list[str]:
    """Files below the project's folder that the SDK would include, relative to that folder."""
    folder = posixpath.dirname(path)
    prefix = f"{folder}/" if folder else ""
    return [item[len(prefix) :] for item in paths if item.startswith(prefix) and item != path]


def _items(root: ElementTree.Element, *tags: str) -> list[ElementTree.Element]:
    return [item for group in root.iter("ItemGroup") for item in group if item.tag in tags and item.get("Include")]


def _expand(pattern: str, candidates: list[str]) -> list[str]:
    pattern = pattern.replace("\\", "/")
    if "*" not in pattern:
        return [pattern]
    return [item for item in candidates if fnmatch(item, pattern.replace("**/", "*"))]


def _windows(path: str) -> str:
    return path.replace("/", "\\")


def _sources(root, folder: str, inside: list[str], paths: set[str], result: Converted) -> None:
    listed = {}
    for item in _items(root, "Compile"):
        for source in _expand(item.get("Include"), inside):
            listed[posixpath.normpath(source)] = item.findtext("Link") or ""
    on_disk = {item.lower(): item for item in inside if item.lower().endswith(".cs")}
    for source, link in listed.items():
        if source.startswith("../") and _join(folder, source) in paths:
            place = link or f"Linked\\{PurePosixPath(source).name}"
            result.items.append(Item("Compile", {"Include": _windows(source), "Link": place}))
            result.sources.append(_join(folder, source))
        elif source.lower() in on_disk:
            result.sources.append(_join(folder, on_disk[source.lower()]))
        else:
            result.notes.append(f"The file {_windows(source)} is listed in the project but does not exist.")

    # The SDK compiles every .cs file below the project, also those that were left out on purpose.
    wanted = {source.lower() for source in listed}
    extra = [item for key, item in sorted(on_disk.items()) if key not in wanted]
    nested = {posixpath.dirname(item) for item in inside if is_project(item)} - {""}
    for project_folder in sorted(nested):
        if any(item.startswith(f"{project_folder}/") for item in extra):
            result.items.append(Item("Compile", {"Remove": f"{_windows(project_folder)}\\**"}))
            result.items.append(Item("EmbeddedResource", {"Remove": f"{_windows(project_folder)}\\**"}))
    left = [item for item in extra if not any(item.startswith(f"{name}/") for name in nested)]
    result.items += [Item("Compile", {"Remove": _windows(item)}) for item in left]
    if left:
        shown = ", ".join(left[:5]) + (" and others" if len(left) > 5 else "")
        result.notes.append(f"These files were never compiled and stay excluded: {shown}")


def _packages(root, folder: str, paths: set[str], read, result: Converted) -> None:
    config = _join(folder, "packages.config")
    if config in paths:
        result.has_package_list = True
        for package in ElementTree.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", read(config)).strip()):
            values = {"Version": package.get("version", "")}
            if package.get("developmentDependency") == "true":
                values["PrivateAssets"] = "all"
            result.packages[package.get("id")] = values
    for item in _items(root, "PackageReference"):
        version = item.get("Version") or item.findtext("Version") or ""
        values = {"Version": version} if version else {}
        if private := item.get("PrivateAssets") or item.findtext("PrivateAssets"):
            values["PrivateAssets"] = private
        result.packages[item.get("Include")] = values
    names = {_simple_name(item.get("Include")) for item in _items(root, "Reference")}
    if _MSTEST_V1 in names:
        result.packages["MSTest.TestFramework"] = {"Version": ""}
    for test_framework, adapter in _TEST_FRAMEWORKS.items():
        if test_framework in result.packages:
            result.is_test = True
            result.packages.setdefault(adapter, {"Version": ""})
            result.packages.setdefault("Microsoft.NET.Test.Sdk", {"Version": ""})


def _simple_name(reference: str) -> str:
    return reference.split(",")[0].strip()


def _references(root, folder: str, paths: set[str], result: Converted) -> None:
    for item in _items(root, "Reference"):
        name = _simple_name(item.get("Include"))
        name = _ASSEMBLIES.get(name.lower(), name)
        hint = (item.findtext("HintPath") or "").replace("\\", "/")
        if name == _MSTEST_V1 or re.search(r"(^|/)packages/", hint):
            continue  # it comes from a package
        if name.lower() in _ASSEMBLIES and _join(folder, hint) not in paths:
            hint = ""  # it points to where Windows or an old Visual Studio keeps this assembly
        if hint:
            result.items.append(Item("Reference", {"Include": name, "HintPath": _windows(hint)}))
            if _join(folder, hint) not in paths:
                result.notes.append(f"The assembly {name} is expected at {_windows(hint)}, which does not exist here.")
            else:
                result.notes.append(f"The assembly {name} is a file. Check that its maker supports modern .NET.")
        elif name in (_WINDOWS_FORMS, _WPF):
            result.is_windows = True
            switch = "UseWindowsForms" if name == _WINDOWS_FORMS else "UseWPF"
            result.properties.append((switch, "true"))
        elif name not in _IMPLICIT and name not in ("PresentationCore", "WindowsBase", "System.Xaml"):
            result.old_references.append(name)
    if _WPF_TYPE in _type_ids(root) and ("UseWPF", "true") not in result.properties:
        result.is_windows = True
        result.properties.append(("UseWPF", "true"))
    if result.is_windows:
        result.properties.append(("EnableWindowsTargeting", "true"))  # it can be compiled on every system
    for item in _items(root, "COMReference"):
        result.notes.append(
            f"The COM library {item.get('Include')} cannot be referenced by `dotnet build`. "
            "Create an interop assembly with tlbimp and reference that file."
        )


def _content(root, folder: str, inside: list[str], read, result: Converted) -> None:
    by_name = {item.lower(): item for item in inside}
    uses_own_names = False
    for item in _items(root, "EmbeddedResource", "Content", "None", "Resource"):
        copy = item.get("CopyToOutputDirectory") or item.findtext("CopyToOutputDirectory") or ""
        for source in _expand(item.get("Include"), inside):
            if PurePosixPath(source).name.lower() in ("packages.config", "app.config"):
                continue
            is_linked = source.startswith("../")
            values = {"Include" if is_linked else "Update": _windows(source)}
            if is_linked:
                values["Link"] = item.findtext("Link") or PurePosixPath(source).name
            if copy and copy != "Never":
                values["CopyToOutputDirectory"] = copy
            if name := item.findtext("LogicalName"):
                values["LogicalName"] = name
            if item.tag in ("EmbeddedResource", "Resource"):
                if item.tag == "EmbeddedResource" and source.lower().endswith(".resx") and not is_linked:
                    if generator := item.findtext("Generator"):
                        values |= {"Generator": generator}
                        values |= {"LastGenOutput": item.findtext("LastGenOutput") or ""}
                    code = by_name.get(source[: -len(".resx")].lower() + ".cs")
                    uses_own_names |= bool(code) and item.find("DependentUpon") is None
                    text = read(_join(folder, by_name[source.lower()])) if source.lower() in by_name else ""
                    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)  # which explains the format
                    if "System.Drawing" in text or "microsoft.net.object" in text:
                        result.has_images = True
                else:
                    values = {("Include" if key == "Update" else key): value for key, value in values.items()}
            if len(values) > 1 or "Include" in values:
                tag = "None" if item.tag == "Content" else item.tag
                result.items.append(Item(tag, values))
    if uses_own_names:  # the names inside the assembly must stay, because code looks resources up by name
        result.properties.append(("EmbeddedResourceUseDependentUponConvention", "false"))


_CONFIGURATION = re.compile(r"'\$\(Configuration\)(?:\|\$\(Platform\))?'\s*==\s*'(\w+)(?:\|([\w ]+))?'")


def _properties(root, path: str, read, result: Converted) -> None:
    common, per_configuration, constants = _read_properties(root, result)
    _merge_equal(common, per_configuration)
    for name, values in per_configuration.items():
        if own := [item for item in constants.get(name, []) if item not in constants.get("", [])]:
            values["DefineConstants"] = f"$(DefineConstants);{';'.join(dict.fromkeys(own))}"
    if constants.get(""):
        common["DefineConstants"] = f"$(DefineConstants);{';'.join(dict.fromkeys(constants['']))}"
    for values in (common, *per_configuration.values()):
        if values.get("NoWarn"):  # the SDK has a list of its own
            values["NoWarn"] = f"$(NoWarn);{values['NoWarn']}"
    common |= _assembly_info([read(source) for source in result.sources if source.endswith("Info.cs")])

    stem = PurePosixPath(path).stem
    first = [(key, value) for key, value in common.items() if _is_needed(key, value, stem)]
    result.properties = [*sorted(first, key=lambda item: item[0] != "OutputType"), *result.properties]
    for name, values in per_configuration.items():
        if own := [(key, value) for key, value in values.items() if _is_needed(key, value, stem)]:
            result.conditional.append((f"'$(Configuration)' == '{name}'", own))


def _read_properties(root, result: Converted) -> tuple[dict, dict[str, dict], dict[str, list[str]]]:
    """Return the properties for all configurations, those of each one, and the constants by configuration."""
    common, per_configuration, constants = {}, {}, {}
    for group in root.findall("PropertyGroup"):
        condition = group.get("Condition", "")
        match = _CONFIGURATION.search(condition)
        if condition and not match:
            result.notes.append(f"Properties with the condition {condition.strip()} were not converted.")
            continue
        if match and (match[2] or "AnyCPU").replace(" ", "") not in ("AnyCPU", "x86", "x64"):
            continue
        name = match[1] if match else ""
        values = {element.tag: (element.text or "").strip() for element in group}
        target = per_configuration.setdefault(name, {}) if match else common
        target |= {key: value for key, value in values.items() if key in _KEPT}
        if values.get("DocumentationFile"):  # its folder contains the configuration, which the SDK knows better
            common["GenerateDocumentationFile"] = "true"
        own = [item.strip() for item in re.split(r"[;, ]", values.get("DefineConstants", ""))]
        constants.setdefault(name, []).extend(
            item for item in own if item not in _KNOWN_CONSTANTS and not item.startswith("$(")
        )
        if values.get("PlatformTarget", "").lower() in ("x86", "x64"):
            platform = values["PlatformTarget"]
            note = f"It was built for {platform} only. Set PlatformTarget again if it loads native code."
            result.notes += [note] if note not in result.notes else []
        for event in ("PreBuildEvent", "PostBuildEvent"):
            if values.get(event):
                _build_event(event, values[event], result)
    when = (root.findtext("PropertyGroup/RunPostBuildEvent") or "").strip()
    if when in ("Always", "OnOutputUpdated") and root.findtext("PropertyGroup/PostBuildEvent"):
        result.notes.append(f"Its PostBuildEvent had the setting {when}. Now it runs after every successful build.")
    return common, per_configuration, constants


def _merge_equal(common: dict, per_configuration: dict[str, dict]) -> None:
    """What all configurations agree on is a common property."""
    for key in _KEPT:
        found = [values.get(key) for values in per_configuration.values()]
        if found and found[0] and all(value == found[0] for value in found):
            common.setdefault(key, found[0])
            for values in per_configuration.values():
                values.pop(key)


def _assembly_info(texts: list[str]) -> dict[str, str]:
    """Attributes in AssemblyInfo.cs would collide with the ones that the SDK creates."""
    if not any(re.search(r"\[assembly:\s*(System\.Reflection\.)?Assembly\w+\(", text) for text in texts):
        return {}
    has_wildcard = any(re.search(r"Assembly(File)?Version\w*\(\"[\d.]*\*", text) for text in texts)
    return {"GenerateAssemblyInfo": "false"} | ({"Deterministic": "false"} if has_wildcard else {})


def _is_needed(key: str, value: str, stem: str) -> bool:
    """Is this different from what the SDK does anyway? `stem` is the name of the project file."""
    if key in ("RootNamespace", "AssemblyName"):
        return value not in ("", stem)
    if key in _SWITCHES:
        return value.lower() == "true"
    return bool(value) and value.lower() != _DEFAULTS.get(key)


def _build_event(event: str, command: str, result: Converted) -> None:
    place = 'BeforeTargets="PreBuildEvent"' if event == "PreBuildEvent" else 'AfterTargets="PostBuildEvent"'
    # These commands are written for the Windows command line and usually copy files.
    command = quoteattr(command).replace("&#10;", "&#xD;&#xA;")
    result.extra.append(
        f"<Target Name=\"{event[:-5]}\" {place} Condition=\"'$(OS)' == 'Windows_NT'\">\n"
        f"  <Exec Command={command} />\n</Target>"
    )
    result.notes.append(f"Its {event} only runs on Windows, so it was not tried here.")


def _targets(root, folder: str, paths: set[str], result: Converted) -> None:
    for element in root.iter("Import"):
        project = element.get("Project", "")
        if _STANDARD_IMPORTS.search(project) or re.search(r"[\\/]packages[\\/]", project):
            continue
        if _join(folder, project) in paths:
            result.extra.append(f"<Import Project={quoteattr(project)} />")
        else:
            result.notes.append(f"The import of {project} was removed, because the file is not part of the solution.")
    for element in root.findall("Target"):
        name = element.get("Name", "")
        if name == "EnsureNuGetPackageBuildImports":
            continue
        # The SDK defines these two later and would replace them.
        if name in ("BeforeBuild", "AfterBuild"):
            element.set("Name", f"Custom{name}")
            element.set("BeforeTargets" if name == "BeforeBuild" else "AfterTargets", name)
        ElementTree.indent(element)
        result.extra.append(ElementTree.tostring(element, encoding="unicode").strip())
        result.notes.append(f"The build step {name} was copied. Check that it still does what you expect.")


# --- What the code needs besides .NET itself

# Parts of .NET Framework that are NuGet packages now.
_NEEDS = {
    r"System\.Configuration\b(?!\.Install)|\bConfigurationManager\b": ["System.Configuration.ConfigurationManager"],
    r"System\.Data\.SqlClient\b": ["System.Data.SqlClient"],
    r"System\.Data\.OleDb\b": ["System.Data.OleDb"],
    r"System\.Data\.Odbc\b": ["System.Data.Odbc"],
    r"System\.Runtime\.Caching\b": ["System.Runtime.Caching"],
    r"System\.DirectoryServices\b(?!\.)|\bDirectoryEntry\b": ["System.DirectoryServices"],
    r"System\.DirectoryServices\.AccountManagement\b": ["System.DirectoryServices.AccountManagement"],
    r"System\.DirectoryServices\.Protocols\b": ["System.DirectoryServices.Protocols"],
    r"System\.Management\b(?!\.Automation)": ["System.Management"],
    r"System\.ServiceProcess\b": ["System.ServiceProcess.ServiceController"],
    r"System\.IO\.Ports\b": ["System.IO.Ports"],
    r"System\.IO\.Packaging\b": ["System.IO.Packaging"],
    # Generated code mentions System.CodeDom.Compiler too, for an attribute that .NET still has.
    r"\b((CSharp|VB)CodeProvider|CodeDomProvider|Code(CompileUnit|Namespace|TypeDeclaration))\b": ["System.CodeDom"],
    r"System\.ComponentModel\.Composition\b": ["System.ComponentModel.Composition"],
    r"System\.Speech\b": ["System.Speech"],
    r"System\.Security\.Cryptography\.Xml\b": ["System.Security.Cryptography.Xml"],
    r"System\.Security\.Cryptography\.Pkcs\b": ["System.Security.Cryptography.Pkcs"],
    r"\bProtectedData\.": ["System.Security.Cryptography.ProtectedData"],
    r"\bEventLog(EntryType|TraceListener)?\b": ["System.Diagnostics.EventLog"],
    r"\bPerformanceCounter\b": ["System.Diagnostics.PerformanceCounter"],
    r"System\.Drawing\b[\s\S]*\b(Bitmap|Graphics|ImageFormat|Font|Brush|Pen|Icon)\b": ["System.Drawing.Common"],
    r"System\.ServiceModel\b": [
        "System.ServiceModel.Http",
        "System.ServiceModel.NetTcp",
        "System.ServiceModel.Primitives",
    ],
}
# Desktop projects get these from Windows Desktop.
_PART_OF_DESKTOP = {
    "System.Configuration.ConfigurationManager", "System.CodeDom", "System.Diagnostics.EventLog",
    "System.Diagnostics.PerformanceCounter", "System.DirectoryServices", "System.Drawing.Common",
    "System.IO.Packaging", "System.Security.Cryptography.Pkcs", "System.Security.Cryptography.ProtectedData",
    "System.Security.Cryptography.Xml",
}  # fmt: skip


def needed_packages(code: str, is_windows: bool) -> list[str]:
    code = _without_comments(code)
    found = [name for pattern, names in _NEEDS.items() if re.search(pattern, code) for name in names]
    return [name for name in dict.fromkeys(found) if not (is_windows and name in _PART_OF_DESKTOP)]


# Parts of .NET Framework without a successor in .NET. The knowledge notes say what to do instead.
_MISSING = {
    r"System\.Runtime\.Remoting\b|\bMarshalByRefObject\b": ".NET Remoting does not exist in .NET",
    r"\bAppDomain\.CreateDomain\b": "Only one AppDomain exists in .NET, so creating one fails",
    r"System\.Web\.(UI|Mvc|Http|Security|SessionState|Hosting|Script|Caching)\b|\bHttpContext\.Current\b": "System.Web "
    "does not exist in .NET",
    r"System\.EnterpriseServices\b": "COM+ (System.EnterpriseServices) does not exist in .NET",
    r"System\.Messaging\b": "MSMQ (System.Messaging) does not exist in .NET",
    r"System\.(Workflow|Activities)\b": "Windows Workflow Foundation does not exist in .NET",
    r"System\.Data\.Linq\b": "LINQ to SQL does not exist in .NET",
    r"\bServiceHost\b": "WCF services need the CoreWCF packages",
    r"System\.Configuration\.Install\b": "Installer classes do not exist in .NET",
    r"\bJavaScriptSerializer\b": "JavaScriptSerializer does not exist in .NET",
}


def missing_technologies(file: str, code: str) -> list[dict]:
    """The first place in this file for every missing part, as notes for a person."""
    found = []
    code = _without_comments(code)
    for pattern, text in _MISSING.items():
        if match := re.search(pattern, code):
            line = code.count("\n", 0, match.start()) + 1
            found.append({"file": file, "text": f"Line {line}: {text}."})
    return found


def _without_comments(code: str) -> str:
    """Blank out comments, and keep the line numbers."""
    return re.sub(r"//[^\n]*|/\*.*?\*/", lambda match: re.sub(r"[^\n]", " ", match[0]), code, flags=re.DOTALL)
