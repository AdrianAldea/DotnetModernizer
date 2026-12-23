"""MCP server: compiles and executes candidate code.

This is the only component that runs generated code. The client starts it with a minimal environment
(no model API keys). It is process isolation only, NOT a security boundary: see docs/architecture.md.
"""

import asyncio
import os
import re
import shutil
import signal
import tempfile
import uuid
from pathlib import Path
from typing import Any

from mcp.server import MCPServer

server = MCPServer("modernizer-sandbox")
_BUILD_TIMEOUT = 180
_RUN_TIMEOUT = 30
_PROJECT = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net10.0</TargetFramework>
    <OutputType>{output}</OutputType>
    <AssemblyName>Candidate</AssemblyName>
    <Nullable>{nullable}</Nullable>
    <ImplicitUsings>{implicit}</ImplicitUsings>
    <DefineConstants>$(DefineConstants);{define}</DefineConstants>
    <UseAppHost>false</UseAppHost>
  </PropertyGroup>
</Project>
"""


async def _run(*command: str, cwd: str | None = None, timeout: int, env: dict | None = None) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=cwd,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError:
        os.killpg(process.pid, signal.SIGKILL)
        await process.wait()
        return -1, f"Timed out after {timeout} seconds."
    return process.returncode or 0, output.decode(errors="replace")


def _dotnet_env() -> dict:
    env = {key: value for key, value in os.environ.items() if key != "SANDBOX_DATABASE_URL"}
    return env | {
        "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
        "DOTNET_NOLOGO": "1",
        "DOTNET_CLI_UI_LANGUAGE": "en",
        "MSBUILDDISABLENODEREUSE": "1",
    }


def _write(directory: str, files: dict[str, str]) -> None:
    for name, content in files.items():
        if Path(name).name != name:
            raise ValueError(f"File names must not contain a path: {name}")
        Path(directory, name).write_text(content, encoding="utf-8")


async def _build(directory: str, files: dict[str, str], *, executable: bool, legacy: bool) -> list[str]:
    """Build in `directory` and return the compiler errors."""
    _write(directory, files)
    project = _PROJECT.format(
        output="Exe" if executable else "Library",
        nullable="disable" if legacy else "enable",
        implicit="disable" if legacy else "enable",
        define="LEGACY" if legacy else "MIGRATED",
    )
    Path(directory, "Candidate.csproj").write_text(project)
    code, output = await _run(
        "dotnet", "build", "-nologo", "-v", "q", "-o", "artifacts",
        cwd=directory, timeout=_BUILD_TIMEOUT, env=_dotnet_env(),
    )  # fmt: skip
    if code == 0:
        return []
    errors = re.findall(r"([\w.-]+\(\d+,\d+\): error \w+: .*?)(?: \[|$)", output, re.MULTILINE)
    return sorted(set(errors)) or [output.strip()[-2000:] or f"dotnet build exited with code {code}"]


def _result(ok: bool, *details: str) -> dict:
    return {"ok": ok, "details": list(details)}


@server.tool()
async def build_csharp(files: dict[str, str]) -> dict[str, Any]:
    """Compile migrated C# files together as a .NET 10 library."""
    with tempfile.TemporaryDirectory() as directory:
        errors = await _build(directory, files, executable=False, legacy=False)
    return _result(not errors, *errors)


@server.tool()
async def compare_behavior(
    legacy_files: dict[str, str], migrated_files: dict[str, str], harness: str, cases: str
) -> dict[str, Any]:
    """Run one harness against legacy and migrated code and compare every output line."""
    outputs = []
    for files, legacy in ((legacy_files, True), (migrated_files, False)):
        with tempfile.TemporaryDirectory() as directory:
            sources = files | {"Harness.cs": harness, "cases.json": cases}
            if errors := await _build(directory, sources, executable=True, legacy=legacy):
                return _result(False, f"{'Legacy' if legacy else 'Migrated'} harness does not compile:", *errors)
            code, output = await _run(
                "dotnet", "artifacts/Candidate.dll", "cases.json",
                cwd=directory, timeout=_RUN_TIMEOUT, env=_dotnet_env(),
            )  # fmt: skip
            if code != 0:
                return _result(False, f"Harness exited with code {code}: {output[-2000:]}")
            outputs.append(output.splitlines())
    legacy_lines, migrated_lines = outputs
    if not legacy_lines:
        return _result(False, "The harness printed nothing, so there is nothing to compare.")
    if len(legacy_lines) != len(migrated_lines):
        return _result(False, f"Legacy printed {len(legacy_lines)} lines, migrated {len(migrated_lines)}.")
    differences = [
        f"legacy: {old} | migrated: {new}" for old, new in zip(legacy_lines, migrated_lines, strict=True) if old != new
    ]
    return _result(not differences, *(differences or [f"{len(legacy_lines)} cases match"]))


@server.tool()
async def validate_sql(setup: list[str], candidate: str, checks: str) -> dict[str, Any]:
    """Apply SQL to a throwaway PostgreSQL database, then run assertions on it."""
    url = os.environ.get("SANDBOX_DATABASE_URL")
    if not url:
        return {"ok": None, "details": ["SANDBOX_DATABASE_URL is not set, so the SQL was not executed."]}
    if not shutil.which("psql"):
        return {"ok": None, "details": ["psql is not installed, so the SQL was not executed."]}

    name = f"modernizer_{uuid.uuid4().hex[:12]}"
    psql = ("psql", "-X", "-q", "-v", "ON_ERROR_STOP=1")
    code, output = await _run(*psql, "-d", url, "-c", f"CREATE DATABASE {name}", timeout=_RUN_TIMEOUT)
    if code != 0:
        return {"ok": None, "details": [f"The sandbox database is not usable: {output.strip()}"]}
    base, _, query = url.partition("?")
    target = base.rsplit("/", 1)[0] + f"/{name}" + (f"?{query}" if query else "")
    try:
        with tempfile.TemporaryDirectory() as directory:
            steps = [("setup", sql) for sql in setup] + [("candidate", candidate), ("check", checks)]
            for index, (stage, sql) in enumerate(steps):
                path = Path(directory, f"{index}_{stage}.sql")
                path.write_text(sql, encoding="utf-8")
                code, output = await _run(*psql, "-1", "-d", target, "-f", str(path), timeout=_RUN_TIMEOUT)
                if code != 0:
                    return _result(False, f"{stage} failed: {output.replace(str(path), stage).strip()[-2000:]}")
    finally:
        await _run(*psql, "-d", url, "-c", f"DROP DATABASE IF EXISTS {name} WITH (FORCE)", timeout=_RUN_TIMEOUT)
    return _result(True, "Applied to PostgreSQL and all assertions passed")


if __name__ == "__main__":
    server.run()
