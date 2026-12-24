"""MCP server: compiles and executes candidate code. The only component that runs generated code.

`dotnet.py` isolates builds and programs. SQL runs in a throwaway database, as a role without rights
outside it.
"""

import asyncio
import hashlib
import os
import secrets
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import psycopg
from mcp.server import MCPServer
from psycopg import conninfo, sql

from . import solution
from .dotnet import BUILD_FAILED, IMAGE, MODE, RUN_SECONDS, TIMED_OUT, SandboxError, compiler_errors, dotnet, execute

server = MCPServer("modernizer-sandbox")
solution.register(server)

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
_ENTRY_POINT = """
public static class ModernizerEntryPoint
{
    public static void Main()
    {
        System.Globalization.CultureInfo.CurrentCulture = System.Globalization.CultureInfo.InvariantCulture;
        foreach (string line in Harness.Run(System.IO.File.ReadAllText("cases.json")))
        {
            System.Console.WriteLine(line);
        }
    }
}
"""
_legacy_outputs: dict[str, list[str]] = {}


async def _run(files: dict[str, str], *, run: bool, legacy: bool) -> tuple[int, str]:
    project = _PROJECT.format(
        output="Exe" if run else "Library",
        nullable="disable" if legacy else "enable",
        implicit="disable" if legacy else "enable",
        define="LEGACY" if legacy else "MIGRATED",
    )
    return await dotnet(files | {"Candidate.csproj": project}, "Candidate.dll cases.json" if run else "")


def _result(ok: bool | None, *details: str, **extra) -> dict[str, Any]:
    return {"ok": ok, "details": list(details), **extra}


@server.tool()
async def check_environment() -> dict[str, Any]:
    """Report whether .NET code and SQL can be executed, and what to do if not."""
    if MODE == "local":
        command, advice = ["dotnet", "--version"], "Install the .NET 10 SDK, or use the docker sandbox."
    else:
        command, advice = ["docker", "image", "inspect", IMAGE], f"Start Docker, then run: docker pull {IMAGE}"
    try:
        code, _ = await execute(command, seconds=20)
    except FileNotFoundError:
        code = -1
    sdk = _result(code == 0, *([] if code == 0 else [advice]))

    return {"mode": MODE, "dotnet": sdk, "database": await _with_database(_check_database)}


async def _check_database() -> dict[str, Any]:
    url = os.environ.get("SANDBOX_DATABASE_URL")
    if not url:
        return _result(False, "SANDBOX_DATABASE_URL is not set.")
    try:
        async with await psycopg.AsyncConnection.connect(url, connect_timeout=5):
            return _result(True)
    except psycopg.Error as error:
        return _result(False, f"Cannot connect: {str(error).strip()}")


@server.tool()
async def build_csharp(files: dict[str, str]) -> dict[str, Any]:
    """Compile migrated C# files together as a .NET 10 library."""
    code, output = await _run(files, run=False, legacy=False)
    return _result(True) if code == 0 else _result(False, *_shorten(compiler_errors(output)))


def _shorten(lines: list[str], limit: int = 20) -> list[str]:
    """Thousands of failures say no more than the first few, and they would fill the model's context."""
    return lines if len(lines) <= limit else [*lines[:limit], f"... and {len(lines) - limit} more"]


async def _harness_output(files: dict[str, str], harness: str, cases: str, *, legacy: bool) -> tuple[list[str], list]:
    """Return (output lines, problems)."""
    side = "Legacy" if legacy else "Migrated"
    sources = files | {"cases.json": cases}
    sources |= {"modernizer/Harness.cs": harness, "modernizer/EntryPoint.cs": _ENTRY_POINT}
    code, output = await _run(sources, run=True, legacy=legacy)
    if code == BUILD_FAILED:
        return [], [f"{side} harness does not compile:", *_shorten(compiler_errors(output))]
    if code == TIMED_OUT:
        return [], [f"{side} code timed out after {RUN_SECONDS} seconds."]
    if code != 0:
        return [], [f"{side} code stopped with exit code {code}: {output[-2000:]}"]
    return output.splitlines(), []


@server.tool()
async def compare_behavior(
    legacy_files: dict[str, str], migrated_files: dict[str, str], harness: str, cases: str
) -> dict[str, Any]:
    """Run one harness against legacy and migrated code and compare every output line."""
    key = hashlib.sha256(repr((sorted(legacy_files.items()), harness, cases)).encode()).hexdigest()
    if key not in _legacy_outputs:
        runs = [_harness_output(legacy_files, harness, cases, legacy=True) for _ in range(2)]
        (lines, problems), (again, _) = await asyncio.gather(*runs)
        if problems:
            # A retry cannot repair the legacy side, so do not blame the candidate.
            raise SandboxError("\n".join(problems))
        if not lines:
            raise SandboxError("The harness printed nothing, so there is nothing to compare.")
        if lines != again:  # such as a new id or the current time
            changed = [f"{one} | {two}" for one, two in zip(lines, again, strict=False) if one != two]
            problems = ["The legacy code gives a different answer in every run:", *_shorten(changed)]
            raise SandboxError("\n".join(problems))
        _legacy_outputs[key] = lines
    expected = _legacy_outputs[key]

    actual, problems = await _harness_output(migrated_files, harness, cases, legacy=False)
    if problems:
        return _result(False, *problems, compiled="does not compile" not in problems[0])
    if len(expected) != len(actual):
        return _result(False, f"Legacy printed {len(expected)} lines, migrated printed {len(actual)}.", compiled=True)
    differences = [f"legacy: {old} | migrated: {new}" for old, new in zip(expected, actual, strict=True) if old != new]
    if differences:
        return _result(False, *_shorten(differences), compiled=True)
    return _result(True, f"{len(expected)} cases match", expected=expected, compiled=True)


@server.tool()
async def validate_sql(setup: list[str], candidate: str, checks: str = "") -> dict[str, Any]:
    """Apply SQL to a throwaway PostgreSQL database as a restricted role, then run assertions on it."""
    return await _with_database(lambda: _validate_sql(setup, candidate, checks))


async def _with_database(work: Callable[[], Awaitable[dict]]) -> dict[str, Any]:
    """Run database code in a thread with its own event loop.

    On Windows, psycopg does not work with the default event loop, and the default is the only one that can
    start processes. So the two need different loops there.
    """

    def run() -> dict:
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            return runner.run(work())

    return await asyncio.to_thread(run)


async def _validate_sql(setup: list[str], candidate: str, checks: str) -> dict[str, Any]:
    url = os.environ.get("SANDBOX_DATABASE_URL")
    if not url:
        return _result(None, "SANDBOX_DATABASE_URL is not set, so the SQL was not executed.")
    name, password = f"modernizer_{uuid.uuid4().hex[:12]}", secrets.token_urlsafe(24)
    identifier = sql.Identifier(name)
    try:
        admin = await psycopg.AsyncConnection.connect(url, autocommit=True, connect_timeout=5)
    except psycopg.Error as error:
        return _result(None, f"The sandbox database is not reachable: {str(error).strip()}")

    async with admin:
        try:
            await admin.execute(
                sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
                    identifier, sql.Literal(password)
                )
            )
            await admin.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(identifier, identifier))
            target = conninfo.make_conninfo(
                url, dbname=name, user=name, password=password, options=f"-c statement_timeout={RUN_SECONDS}s"
            )
            steps = [("setup", text) for text in setup] + [("candidate", candidate), ("check", checks)]
            async with await psycopg.AsyncConnection.connect(target, autocommit=True) as connection:
                for stage, text in steps:
                    if not text.strip():
                        continue
                    try:
                        async with asyncio.timeout(RUN_SECONDS + 5):
                            await connection.execute(text)
                    except psycopg.Error as error:
                        return _result(False, f"{stage} failed: {str(error).strip()[-2000:]}", stage=stage)
                    except TimeoutError:
                        return _result(False, f"{stage} timed out.", stage=stage)
        finally:
            await admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(identifier))
            await admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(identifier))
    return _result(True, "All assertions passed" if checks.strip() else "Applied without errors")


if __name__ == "__main__":
    server.run()
