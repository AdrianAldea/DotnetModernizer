"""MCP server: static analysis of legacy source. It never runs that source and has no database access.

C# goes through Roslyn (see analyzer/Analyzer.cs), so dependencies are real symbols. T-SQL uses patterns.
"""

import json
import re
from pathlib import Path
from typing import Any

from mcp.server import MCPServer

from .dotnet import BUILD_FAILED, SandboxError, compiler_errors, dotnet

server = MCPServer("modernizer-analysis")
_ANALYZER = Path(__file__).parent / "analyzer"
_ANALYZER_FILES = ("Analyzer.cs", "BreakingChanges.cs", "ChangedMethods.cs", "OwnMethods.cs", "Analyzer.csproj")

SQL_RISKS = {
    "identity": (r"\bIDENTITY\s*\(", "IDENTITY column"),
    "tsql-type": (r"\b(NVARCHAR|BIT|DATETIME)\b", "T-SQL data type"),
    "result-set-procedure": (r"\bCREATE\s+PROC(EDURE)?\b", "Stored procedure returning rows"),
    "top": (r"\bSELECT\s+TOP\b", "TOP row limit"),
    "date-functions": (r"\b(GETDATE|DATEADD|DATEDIFF)\b", "T-SQL date function"),
    "null-ordering": (r"\bORDER\s+BY\b", "ORDER BY that may depend on NULL ordering"),
    "collation": (r"\bcollat(e|ion)\b", "Text comparison that depends on the collation"),
    "dynamic-sql": (r"\bsp_executesql\b|\bEXEC(UTE)?\s*\(", "Dynamic SQL"),
    "cursor": (r"\bDECLARE\s+\w+\s+CURSOR\b", "Cursor"),
    "temp-table": (r"(?<!\w)#\w+", "Temporary table"),
    "nolock": (r"\bNOLOCK\b", "NOLOCK hint, which PostgreSQL does not need"),
}


@server.tool()
async def analyze_csharp(projects: dict[str, dict[str, str]], seconds: int = 60) -> dict[str, Any]:
    """Analyze projects, given as {project: {file: source}}. Returns facts for every file.

    A project is analyzed as a whole, because dependencies need the symbols of all its files.
    """
    return await _analyzer(projects, "Analyzer.dll", seconds)


async def _analyzer(projects: dict[str, dict[str, str]], program: str, seconds: int) -> Any:
    files = {name: (_ANALYZER / name).read_text("utf-8") for name in _ANALYZER_FILES}
    code, output = await dotnet(files | {"input.json": json.dumps(projects)}, program, seconds)
    if code == BUILD_FAILED:
        raise SandboxError("The analyzer does not compile:\n" + "\n".join(compiler_errors(output)))
    if code != 0:
        raise SandboxError(f"The analyzer stopped with exit code {code}: {output[-2000:]}")
    return json.loads(output)


# Projects since .NET 6 use these without declaring them. Without them, few symbols would resolve.
_IMPLICIT_USINGS = "\n".join(
    f"global using global::{name};"
    for name in (
        "System",
        "System.Collections.Generic",
        "System.IO",
        "System.Linq",
        "System.Net.Http",
        "System.Threading",
        "System.Threading.Tasks",
    )
)


_LARGE = 30_000_000  # characters
_SCAN_SECONDS = 600


@server.tool()
async def find_breaking_changes(
    files: dict[str, str], groups: list[dict[str, list[str]]] | None = None
) -> dict[str, Any]:
    """Find code in a .NET solution that behaves differently in newer versions.

    A group is a project: {"files": its own files, "context": files of the projects it uses}. Without groups,
    everything is one project. Then types with the same name in different projects hide each other.
    Returns {"found": [{"id", "since", "description", "file", "line"}]}.
    """
    groups = groups or [{"files": list(files), "context": []}]
    if sum(len(files[name]) for group in groups for name in group["files"] + group["context"]) > _LARGE:
        groups = [{"files": group["files"], "context": []} for group in groups]
    projects = {
        str(index): {"@usings.cs": _IMPLICIT_USINGS}
        | {f"@{name}": files[name] for name in group["context"]}
        | {name: files[name] for name in group["files"]}
        for index, group in enumerate(groups)
    }
    analyzed = await analyze_csharp(projects, _SCAN_SECONDS)
    found = [
        change | {"file": file}
        for project in analyzed.values()
        for file, facts in project.items()
        for change in facts["breakingChanges"]
    ]
    return {"found": sorted(found, key=lambda change: (change["file"], change["line"], change["id"]))}


@server.tool()
async def changed_methods(before: dict[str, str], after: dict[str, str]) -> dict[str, Any]:
    """Compare two versions of the same C# files. Returns {"methods": [...]} with the methods whose code differs.

    See ChangedMethod in analyzer/ChangedMethods.cs for the fields.
    """
    return {"methods": await _analyzer({"before": before, "after": after}, "Analyzer.dll changes", 60)}


@server.tool()
async def call_own_methods(files: dict[str, str], calls: dict[str, str]) -> dict[str, Any]:
    """Turn calls of extension methods into calls of the static method: `a.B(c)` becomes `Own.B(a, c)`.

    `calls` names the class for each call, as {"A.cs:12:MinBy": "Own"}. Returns {"files": the files that changed}.
    """
    return {"files": await _analyzer({"files": files, "calls": calls}, "Analyzer.dll calls", 60)}


@server.tool()
def analyze_tsql(source: str) -> dict[str, Any]:
    """List the declared objects, referenced objects and migration risks of one T-SQL script."""
    code = re.sub(r"--[^\n]*|/\*.*?\*/", " ", source, flags=re.DOTALL)
    part = r"(?:\[[^\]]+\]|\w+)"  # Orders or [Order Details]
    name = rf"({part}(?:\.{part})*)"
    objects = rf"\bCREATE\s+(?:OR\s+ALTER\s+)?(?:TABLE|VIEW|PROC(?:EDURE)?|FUNCTION)\s+{name}"
    uses = rf"\b(?:FROM|JOIN|INTO|UPDATE|REFERENCES|EXEC(?:UTE)?|APPLY)\s+{name}"

    def bare(names: list[str]) -> set[str]:
        return {re.findall(part, name)[-1].strip("[]") for name in names}

    declares = bare(re.findall(objects, code, re.IGNORECASE))
    # Functions are called in expressions, so every schema-qualified name counts too.
    references = bare(
        re.findall(uses, code, re.IGNORECASE) + re.findall(rf"(?<!\w)\[?dbo\]?\.{part}", code, re.IGNORECASE)
    )
    risks = []
    for rule, (pattern, description) in SQL_RISKS.items():
        if match := re.search(pattern, source, re.IGNORECASE):
            line = source.count("\n", 0, match.start()) + 1
            risks.append({"id": rule, "description": description, "line": line})
    return {
        "declares": sorted(declares),
        "references": sorted(references - declares),
        "risks": sorted(risks, key=lambda risk: risk["line"]),
    }


if __name__ == "__main__":
    server.run()
