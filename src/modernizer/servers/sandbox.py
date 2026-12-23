"""MCP server: compiles and executes candidate code in throwaway containers.

This is the only component that runs generated code. Every call starts a new container without network,
host files, root or capabilities, and removes it afterwards: see docs/adr/0004-container-sandbox.md.
"""

import asyncio
import contextlib
import io
import json
import re
import tarfile
import uuid
from pathlib import Path
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

server = MCPServer("modernizer-sandbox")
DOTNET_IMAGE = "mcr.microsoft.com/dotnet/sdk:10.0"
POSTGRES_IMAGE = "postgres:16"
_DOTNET_USER = 1654  # the "app" user of the .NET images
_POSTGRES_USER = 999  # the "postgres" user of the PostgreSQL image
_TIMEOUT = 300  # for a whole container; the scripts below set shorter limits per step
_OUTPUT_LIMIT = 1_000_000
_slots = asyncio.Semaphore(4)  # containers at the same time, so at most 8 GB of memory
_legacy_outputs: dict[str, str] = {}  # by input, so retries do not run the same legacy code again

# Exit codes of the scripts. Any other code means that the sandbox itself failed, not the candidate.
_BUILD_FAILED = 100
_RUN_FAILED = 101
_SETUP_FAILED = 102
_KILLED = 137

_LIMITS = (
    "--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
    "--memory=2g", "--memory-swap=2g", "--cpus=2", "--pids-limit=256",
)  # fmt: skip

_BUILD = f"""
timeout -s KILL 180 dotnet build -nologo -v q -p:UseSharedCompilation=false -o artifacts > /tmp/build.log 2>&1
code=$?
if [ $code -ne 0 ]; then cat /tmp/build.log; echo "dotnet build exited with code $code"; exit {_BUILD_FAILED}; fi
"""
_RUN = f"""
timeout -s KILL 30 dotnet artifacts/Candidate.dll cases.json
code=$?
if [ $code -ne 0 ]; then echo "Harness exited with code $code (137 means killed by a limit)"; exit {_RUN_FAILED}; fi
"""
# Candidates run as a role that is not a superuser, so they cannot read files or start programs through
# PostgreSQL. \restrict makes psql refuse its own commands, such as \! which starts a shell.
_SQL = f"""
set -e
export PGHOST=/tmp
initdb -D /tmp/data -U postgres -A trust -E UTF8 --locale=en_US.utf8 --no-sync > /tmp/setup.log
pg_ctl -D /tmp/data -o "-c listen_addresses='' -k /tmp -c fsync=off" -l /tmp/server.log -w start > /tmp/setup.log
psql -X -q -U postgres -c "CREATE ROLE candidate LOGIN" -c "CREATE DATABASE candidate OWNER candidate"
key=$(tr -d - < /proc/sys/kernel/random/uuid)
for file in *.sql; do
    timeout -s KILL 30 psql -X -q -1 -v ON_ERROR_STOP=1 -U candidate -c "\\restrict $key" -f "$file" && continue
    case $file in *_setup.sql) exit {_SETUP_FAILED};; *) exit {_RUN_FAILED};; esac
done
"""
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


def _archive(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, content in files.items():
            if Path(name).name != name:
                raise ToolError(f"File names must not contain a path: {name}")
            data = content.encode()
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    return buffer.getvalue()


async def _container(image: str, user: int, script: str, files: dict[str, str]) -> tuple[int, str]:
    async with _slots:
        return await _run_container(image, user, script, files)


async def _run_container(image: str, user: int, script: str, files: dict[str, str]) -> tuple[int, str]:
    """Run a bash script next to `files` in a new container and return (exit code, output).

    The files travel over stdin, so nothing from the host is mounted. The script's stdout and stderr both
    arrive on stdout, which leaves stderr for errors of Docker itself.
    """
    archive = _archive(files)
    name = f"modernizer-{uuid.uuid4().hex[:12]}"
    tmpfs = f"uid={user},gid={user},mode=700,size=1g"
    try:
        process = await asyncio.create_subprocess_exec(
            "docker", "run", "--rm", "-i", f"--name={name}", "--pull=never", "--log-driver=none", *_LIMITS,
            f"--user={user}:{user}", f"--tmpfs=/work:{tmpfs}", f"--tmpfs=/tmp:{tmpfs}", "--workdir=/work",
            "--env=HOME=/tmp", "--env=DOTNET_CLI_TELEMETRY_OPTOUT=1", "--env=DOTNET_NOLOGO=1",
            "--env=DOTNET_CLI_UI_LANGUAGE=en", "--env=MSBUILDDISABLENODEREUSE=1",
            "--entrypoint=timeout", image, "-s", "KILL", str(_TIMEOUT),
            "bash", "-c", f"exec 2>&1\ntar -x --no-same-owner || exit 1\n{script}",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
    except FileNotFoundError as error:
        raise ToolError("Docker is not installed. The sandbox needs it to run generated code.") from error

    output = bytearray()
    try:
        async with asyncio.timeout(_TIMEOUT + 30):
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):  # docker failed before reading
                process.stdin.write(archive)
                await process.stdin.drain()
            process.stdin.close()
            while chunk := await process.stdout.read(65536):
                output += chunk
                if len(output) > _OUTPUT_LIMIT:
                    return _KILLED, f"Stopped: printed more than {_OUTPUT_LIMIT} bytes."
            docker_error = (await process.stderr.read()).decode(errors="replace").strip()
            code = await process.wait()
    except TimeoutError:
        return _KILLED, f"Stopped after {_TIMEOUT} seconds."
    finally:
        if process.returncode is None:
            # Kill the client first: removing the container blocks while the client has unread output.
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            remove = await asyncio.create_subprocess_exec(
                "docker", "rm", "-f", name, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
            )
            await remove.wait()

    text = output.decode(errors="replace")
    if code not in (0, _BUILD_FAILED, _RUN_FAILED, _SETUP_FAILED, _KILLED):
        hint = ""
        if "No such image" in docker_error:
            hint = f" Run: docker pull {image}"
        elif "Docker daemon" in docker_error or "docker API" in docker_error:
            hint = " Start Docker and try again."
        raise ToolError(f"The sandbox container failed ({code}): {docker_error or text.strip()[-2000:]}.{hint}")
    if code == _KILLED:
        text += "\nThe container was killed. It probably reached its memory or time limit."
    return code, text


async def _dotnet(files: dict[str, str], *, run: bool, legacy: bool) -> tuple[int, str]:
    project = _PROJECT.format(
        output="Exe" if run else "Library",
        nullable="disable" if legacy else "enable",
        implicit="disable" if legacy else "enable",
        define="LEGACY" if legacy else "MIGRATED",
    )
    script = _BUILD + _RUN if run else _BUILD
    return await _container(DOTNET_IMAGE, _DOTNET_USER, script, files | {"Candidate.csproj": project})


async def _run_legacy(files: dict[str, str]) -> tuple[int, str]:
    key = json.dumps(files, sort_keys=True)
    if key in _legacy_outputs:
        return 0, _legacy_outputs[key]
    code, output = await _dotnet(files, run=True, legacy=True)
    if code == 0:  # a failure may be temporary, so it is not kept
        _legacy_outputs[key] = output
    return code, output


def _compiler_errors(output: str) -> list[str]:
    errors = re.findall(r"([\w.-]+\(\d+,\d+\): error \w+: .*?)(?: \[|$)", output, re.MULTILINE)
    return sorted(set(errors)) or [output.strip()[-2000:]]


def _result(ok: bool | None, *details: str) -> dict:
    return {"ok": ok, "details": list(details)}


@server.tool()
async def build_csharp(files: dict[str, str]) -> dict[str, Any]:
    """Compile migrated C# files together as a .NET 10 library."""
    code, output = await _dotnet(files, run=False, legacy=False)
    return _result(True) if code == 0 else _result(False, *_compiler_errors(output))


@server.tool()
async def compare_behavior(
    legacy_files: dict[str, str], migrated_files: dict[str, str], harness: str, cases: str
) -> dict[str, Any]:
    """Run one harness against legacy and migrated code and compare every line. ok is null if it cannot compare."""
    inputs = {"Harness.cs": harness, "cases.json": cases}
    runs = await asyncio.gather(
        _run_legacy(legacy_files | inputs), _dotnet(migrated_files | inputs, run=True, legacy=False)
    )
    outputs = []
    for (code, output), legacy in zip(runs, (True, False), strict=True):
        if code != 0:
            ok = None if legacy else False  # a harness that fails on legacy code says nothing about the candidate
            side = "legacy" if legacy else "migrated"
            if code == _BUILD_FAILED:
                return _result(ok, f"The harness does not compile with the {side} code:", *_compiler_errors(output))
            return _result(ok, f"The harness failed with the {side} code: {output.strip()[-2000:]}")
        outputs.append(output.splitlines())
    legacy_lines, migrated_lines = outputs
    if not legacy_lines:
        return _result(None, "The harness printed nothing, so there is nothing to compare.")
    if len(legacy_lines) != len(migrated_lines):
        return _result(False, f"Legacy printed {len(legacy_lines)} lines, migrated {len(migrated_lines)}.")
    differences = [
        f"legacy: {old} | migrated: {new}" for old, new in zip(legacy_lines, migrated_lines, strict=True) if old != new
    ]
    return _result(not differences, *(differences or [f"{len(legacy_lines)} cases match"]))


@server.tool()
async def validate_sql(setup: list[str], candidate: str, checks: str) -> dict[str, Any]:
    """Apply SQL to a throwaway PostgreSQL database, then run assertions on it. ok is null if the setup fails."""
    steps = [("setup", sql) for sql in setup] + [("candidate", candidate), ("check", checks)]
    files = {f"{index:03}_{stage}.sql": sql for index, (stage, sql) in enumerate(steps)}
    code, output = await _container(POSTGRES_IMAGE, _POSTGRES_USER, _SQL, files)
    output = re.sub(r"\b\d{3}_(setup|candidate|check)\.sql", r"\1", output).strip()[-2000:]
    if code == _SETUP_FAILED:  # says nothing about the candidate, which did not run
        return _result(None, "The SQL of a dependency failed, so this file was not executed:", output)
    if code != 0:
        return _result(False, output)
    return _result(True, "Applied to PostgreSQL and all assertions passed")


if __name__ == "__main__":
    server.run()
