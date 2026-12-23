"""Attacks on the sandbox. Each test runs hostile code and checks that the container stops it."""

import asyncio

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from modernizer.servers import sandbox
from modernizer.servers.sandbox import compare_behavior, validate_sql

pytestmark = pytest.mark.usefixtures("sandbox_images")


async def run_csharp(body: str) -> str:
    """Run C# statements as the migrated program and return what the sandbox reported."""
    harness = f"""
    using System; using System.IO; using System.Linq; using System.Net.Sockets; using System.Collections.Generic;
    public static class Harness
    {{
        public static void Main()
        {{
    #if LEGACY
            Console.WriteLine("legacy");
    #else
            {body}
    #endif
        }}
    }}
    """
    result = await compare_behavior({}, {}, harness, "[]")
    assert result["ok"] is False
    return "\n".join(result["details"])


def attempt(action: str) -> str:
    return f"""try {{ {action}; Console.WriteLine("allowed"); }}
               catch (Exception error) {{ Console.WriteLine("blocked " + error.GetType().Name); }}"""


async def test_generated_code_has_no_network():
    details = await run_csharp(attempt('new TcpClient().Connect("1.1.1.1", 443)'))
    assert "migrated: blocked SocketException" in details


async def test_generated_code_cannot_write_outside_its_scratch_folders():
    assert "migrated: blocked" in await run_csharp(attempt('File.WriteAllText("/usr/share/dotnet/x", "")'))


async def test_generated_code_is_not_root_and_has_no_capabilities():
    show = 'File.ReadLines("/proc/self/status").Where(line => line.StartsWith("Uid") || line.StartsWith("CapEff"))'
    details = await run_csharp(f'Console.WriteLine(string.Join(" ", {show}));')
    assert "Uid:\t1654\t1654" in details
    assert "CapEff:\t0000000000000000" in details


async def test_memory_is_limited():
    fill = "var all = new List<byte[]>(); while (true) { all.Add(new byte[50_000_000]); Array.Fill(all[^1], (byte)1); }"
    details = await run_csharp(fill)
    assert "OutOfMemory" in details or "killed" in details


async def test_endless_output_is_cut_off_and_the_container_is_removed():
    assert "printed more than" in await run_csharp("while (true) Console.WriteLine(new string('x', 1000));")
    command = ("docker", "ps", "-a", "--filter=name=modernizer-", "--format={{.Names}}")
    process = await asyncio.create_subprocess_exec(*command, stdout=asyncio.subprocess.PIPE)
    assert (await process.communicate())[0] == b""


async def test_a_program_that_never_ends_is_killed(monkeypatch):
    monkeypatch.setattr(sandbox, "_RUN", sandbox._RUN.replace("KILL 30", "KILL 3"))
    assert "exited with code 137" in await run_csharp("while (true) { }")


@pytest.mark.parametrize(
    ("sql", "error"),
    [
        ("SELECT 1 \\! touch /tmp/escaped\n;", "backslash commands are restricted"),
        ("COPY (SELECT 1) TO PROGRAM 'id';", "permission denied"),
        ("SELECT pg_read_file('/etc/passwd');", "permission denied"),
        ("SET SESSION AUTHORIZATION postgres;", "permission denied"),
    ],
)
async def test_sql_cannot_leave_the_database(sql, error):
    result = await validate_sql([], sql, "SELECT 1;")
    assert result["ok"] is False
    assert result["details"][0].startswith("psql:candidate:1:")
    assert error in result["details"][0]


async def test_failing_assertion_fails_the_unit():
    result = await validate_sql(
        ["CREATE TABLE t (a int);"], "INSERT INTO t VALUES (1);", "DO 'BEGIN ASSERT false; END';"
    )
    assert result["ok"] is False
    assert "psql:check:1: ERROR:  assertion failed" in result["details"][0]


@pytest.mark.parametrize("name", ["DOTNET_IMAGE", "POSTGRES_IMAGE"])
async def test_a_broken_sandbox_is_not_blamed_on_the_candidate(monkeypatch, name):
    monkeypatch.setattr(sandbox, name, "modernizer/missing:0")
    with pytest.raises(ToolError, match="docker pull modernizer/missing:0"):
        if name == "DOTNET_IMAGE":
            await sandbox.build_csharp({})
        else:
            await validate_sql([], "SELECT 1;", "SELECT 1;")


async def test_a_harness_that_fails_on_legacy_code_is_not_blamed_on_the_candidate():
    result = await compare_behavior({}, {}, "#if LEGACY\n#error broken\n#endif", "[]")
    assert result["ok"] is None
    assert "does not compile with the legacy code" in result["details"][0]


async def test_a_failing_dependency_is_not_blamed_on_the_candidate():
    result = await validate_sql(["CREATE TABLE broken (;"], "SELECT 1;", "SELECT 1;")
    assert result["ok"] is None
    assert "psql:setup:1: ERROR" in result["details"][1]


async def test_retries_do_not_run_the_legacy_code_again(monkeypatch):
    legacy_runs, dotnet = [], sandbox._dotnet

    async def counted(files, *, run, legacy):
        legacy_runs.append(legacy)
        return await dotnet(files, run=run, legacy=legacy)

    monkeypatch.setattr(sandbox, "_dotnet", counted)
    monkeypatch.setattr(sandbox, "_legacy_outputs", {})
    harness = "System.Console.WriteLine(Answer.Value);"
    legacy = {"Answer.cs": "public static class Answer { public const int Value = 42; }"}
    wrong = {"Answer.cs": legacy["Answer.cs"].replace("42", "41")}
    assert (await compare_behavior(legacy, wrong, harness, "[]"))["details"] == ["legacy: 42 | migrated: 41"]
    assert (await compare_behavior(legacy, legacy, harness, "[]"))["ok"] is True
    assert sorted(legacy_runs) == [False, False, True]
