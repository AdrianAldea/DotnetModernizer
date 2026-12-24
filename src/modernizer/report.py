"""Writes the migrated solution and a report that states how strongly each file was verified."""

import json
import re
from pathlib import Path

from .project import Project

_EVIDENCE = {
    "behavior": "Same output as the legacy code on the recorded cases",
    "executed": "Ran on PostgreSQL and passed its assertions",
    "applied": "PostgreSQL accepts it; results were NOT tested",
    "compiled": "Compiles only; behavior was NOT tested",
    "not executed": "NOT executed",
}
_REJECTION = {
    "behavior": "Rejected: behaves differently from the legacy code",
    "executed": "Rejected: fails on PostgreSQL",
    "applied": "Rejected: PostgreSQL does not accept it",
    "compiled": "Rejected: does not compile",
    "policy": "Rejected by policy rules",
    "answer": "The model gave no usable answer",
}


def evidence(result: dict) -> str:
    if result["status"] == "blocked":
        return "Not attempted, because a dependency was not migrated"
    return (_REJECTION if result["status"] == "escalated" else _EVIDENCE)[result["level"]]


_LIBRARY = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net10.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>
</Project>
"""
_TESTS = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net10.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <IsPackable>false</IsPackable>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.14.1" />
    <PackageReference Include="xunit" Version="2.9.3" />
    <PackageReference Include="xunit.runner.visualstudio" Version="3.1.4" />
  </ItemGroup>
  <ItemGroup>
    <ProjectReference Include="../../src/{name}/{name}.csproj" />
    <None Include="**/*.json;**/*.txt" Exclude="bin/**;obj/**" CopyToOutputDirectory="PreserveNewest" />
  </ItemGroup>
</Project>
"""
# Expected values were printed by the legacy code, not written by a model or a person.
_TEST_CLASS = """using System.Globalization;
using Xunit;

namespace {space};

public sealed class CharacterizationTests
{{
    private static string PathTo(string file) => Path.Combine(AppContext.BaseDirectory, "{folder}", file);

    public static TheoryData<int, string> LegacyOutput()
    {{
        var data = new TheoryData<int, string>();
        foreach (var (index, line) in File.ReadAllLines(PathTo("legacy-output.txt")).Index())
        {{
            data.Add(index, line);
        }}
        return data;
    }}

    [Theory]
    [MemberData(nameof(LegacyOutput))]
    public void Matches_legacy_output(int index, string expected)
    {{
        CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
        Assert.Equal(expected, Harness.Run(File.ReadAllText(PathTo("cases.json"))).ElementAt(index));
    }}
}}
"""


def metrics(results: dict[str, dict]) -> dict:
    passed = [result for result in results.values() if result["status"] == "passed"]
    usage = [result.get("usage", {}) for result in results.values()]
    summary = {
        "units": len(results),
        "passed": len(passed),
        "passed_first_attempt": sum(result["attempts"] == 1 for result in passed),
        "passed_after_reflection": sum(result["attempts"] > 1 for result in passed),
        "needs_review": sum(result["status"] == "needs_review" for result in results.values()),
        "escalated": sum(result["status"] == "escalated" for result in results.values()),
        "blocked": sum(result["status"] == "blocked" for result in results.values()),
        "input_tokens": sum(item.get("input_tokens", 0) for item in usage),
        "output_tokens": sum(item.get("output_tokens", 0) for item in usage),
    }
    if calls := sum(item.get("calls", 0) for item in usage):  # recorded answers have none
        summary["model_calls"] = calls
        # Calls can overlap, so this can be more than the duration of the run.
        summary["model_seconds"] = round(sum(item["seconds"] for item in usage if item), 1)
    return summary


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_solution(project: Project, plan: list[dict], results: dict[str, dict], out: Path) -> None:
    """Write the accepted files as a buildable solution, with xUnit tests where behavior was compared."""
    name = project.root_namespace
    source, tests, has_tests = out / "src" / name, out / "tests" / f"{name}.Tests", False
    accepted = [unit for unit in plan if results[unit["id"]]["status"] in ("passed", "needs_review")]
    for unit in accepted:
        result = results[unit["id"]]
        _write((out / "sql" if unit["kind"] == "sql" else source) / unit["target"], result["code"])
        for source_file, expected in result["expected"].items():
            has_tests = True
            check = project.behavior_checks[source_file]
            folder = re.sub(r"\W", "_", source_file.removesuffix(".cs")) + "Checks"
            space = f"{name}.Tests.{folder}"
            harness = f"namespace {space};\n\n{project.read(check.harness)}"
            _write(tests / folder / "Harness.cs", harness)
            _write(tests / folder / "cases.json", project.read(check.cases))
            _write(tests / folder / "legacy-output.txt", "\n".join(expected) + "\n")
            _write(tests / folder / "CharacterizationTests.cs", _TEST_CLASS.format(space=space, folder=folder))
    if not any(unit["kind"] == "csharp" for unit in accepted):
        return
    projects = [f"src/{name}/{name}.csproj"]
    _write(source / f"{name}.csproj", _LIBRARY)
    if has_tests:
        projects.append(f"tests/{name}.Tests/{name}.Tests.csproj")
        _write(tests / f"{name}.Tests.csproj", _TESTS.format(name=name))
    items = "".join(f'  <Project Path="{path}" />\n' for path in projects)
    _write(out / f"{name}.slnx", f"<Solution>\n{items}</Solution>\n")


def write_report(project: Project, settings: dict, state: dict, out: Path) -> dict:
    plan, results, integration = state["plan"], state["results"], state["integration"]
    write_solution(project, plan, results, out)

    summary = metrics(results) | {"integration_ok": integration["ok"]}
    lines = [f"# Migration report: {project.name}", ""]
    lines += [f"Model: `{settings['model']}`. Sandbox: `{settings['sandbox']}`.", ""]
    if settings["model"] == "replay":
        lines += ["> Recorded answers were used. These numbers test the pipeline, not a model.", ""]
    lines += ["| Metric | Value |", "|---|---|"]
    lines += [f"| {key.replace('_', ' ')} | {value} |" for key, value in summary.items()]
    if not integration["ok"]:
        lines += ["", "**The accepted files do not work together:**", "", "```text"]
        lines += [*integration["details"], "```"]
    lines += ["", "| Source | Target | Status | Attempts | Evidence |", "|---|---|---|---|---|"]
    for unit in plan:
        result = results[unit["id"]]
        lines.append(
            f"| {unit['id']} | {unit['target']} | {result['status']} | {result['attempts']} | {evidence(result)} |"
        )
    for unit in plan:
        result = results[unit["id"]]
        notes = result.get("notes", "") if settings["model"] != "replay" else ""
        if result["history"] or notes:
            lines += ["", f"## {unit['id']}"]
        if notes:
            lines += ["", f"Author's notes: {notes}"]
        for entry in result["history"]:
            lines += ["", f"Attempt {entry['attempt']} failed:", "", "```text", entry["failure"], "```"]
            lines += ["", f"Lesson: {entry['lesson']}"] if entry["lesson"] else []
    _write(out / "report.md", "\n".join(lines) + "\n")
    _write(out / "report.json", json.dumps({"metrics": summary, "results": results}, indent=2))
    return summary
