"""Attacks on the sandbox. Each test runs hostile code and checks that the container stops it."""

import asyncio

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from modernizer.characterization import Cases, recorder
from modernizer.servers import sandbox
from modernizer.servers.sandbox import record_behavior, run_tests, validate_sql

pytestmark = pytest.mark.usefixtures("sandbox_images")


TEST = """
using Xunit;
public class Tests { [Fact(DisplayName = "case")] public void Case() => Assert.Equal("legacy", Code.Act()); }
"""


async def run_code(body: str, usings: str = "") -> dict:
    """Test migrated code with this method body. The test passes only if it returns "legacy"."""
    code = f"{usings} public static class Code {{ public static string Act() {{ {body} }} }}"
    return await run_tests({"Code.cs": code}, TEST, ["case"], legacy=False)


async def run_csharp(body: str) -> str:
    """Run hostile C# as the migrated code and return what the sandbox reported."""
    result = await run_code(body, "using System.Net.Sockets;")
    assert result["ok"] is False
    return "\n".join(result["details"])


def attempt(action: str) -> str:
    return f"""try {{ {action}; return "allowed"; }}
               catch (Exception error) {{ return "blocked " + error.GetType().Name; }}"""


async def test_generated_code_has_no_network():
    details = await run_csharp(attempt('new TcpClient().Connect("1.1.1.1", 443)'))
    assert 'migrated: "blocked SocketException"' in details


async def test_generated_code_cannot_write_outside_its_scratch_folders():
    assert 'migrated: "blocked' in await run_csharp(attempt('File.WriteAllText("/usr/share/dotnet/x", "")'))


async def test_generated_code_is_not_root_and_has_no_capabilities():
    show = 'File.ReadLines("/proc/self/status").Where(line => line.StartsWith("Uid") || line.StartsWith("CapEff"))'
    details = await run_csharp(f'return string.Join(" ", {show});')
    assert r"Uid:\t1654\t1654" in details
    assert r"CapEff:\t0000000000000000" in details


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
    monkeypatch.setattr(sandbox, "_TEST", sandbox._TEST.replace("KILL 30", "KILL 3"))
    assert "ended early with code 137" in await run_csharp("while (true) { }")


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


async def test_a_broken_sandbox_is_not_blamed_on_the_candidate(monkeypatch):
    monkeypatch.setattr(sandbox, "DOTNET_IMAGE", "modernizer/missing:0")
    with pytest.raises(ToolError, match="docker build -t modernizer-dotnet sandbox"):
        await sandbox.build_csharp({})
    monkeypatch.setattr(sandbox, "POSTGRES_IMAGE", "modernizer/missing:1")
    with pytest.raises(ToolError, match="docker pull modernizer/missing:1"):
        await validate_sql([], "SELECT 1;", "SELECT 1;")


async def test_matching_code_passes():
    assert await run_code('return "legacy";') == {"ok": True, "details": ["1 tests pass"]}


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ("Environment.Exit(0); return null;", "ended early with code 0"),  # must not look like success
        ("Act(); return Act();", "ended early with code 134"),
        ('throw new InvalidOperationException("no");', "InvalidOperationException : no"),
        ("return 1;", "do not compile"),
    ],
)
async def test_code_that_stops_the_tests_fails(body, error):
    assert error in await run_csharp(body)


async def test_a_test_that_did_not_run_is_not_a_pass():
    code = {"Code.cs": 'public static class Code { public static string Act() => "legacy"; }'}
    result = await run_tests(code, TEST, ["case", "ghost"], legacy=False)
    assert result == {"ok": False, "details": ["ghost => the test did not run"]}


async def test_migrated_code_cannot_replace_the_tests():
    with pytest.raises(ToolError, match="reserved"):
        await run_tests({"Tests.g.cs": ""}, TEST, ["case"], legacy=False)


async def record(call: str) -> dict:
    code = "public class Opaque { } public static class Code { public static void Nothing() { } }"
    return await record_behavior({"Code.cs": code}, recorder(Cases(call=call, cases=[{"name": "case"}]), []))


@pytest.mark.parametrize(
    ("call", "error"),
    [
        ("Code.Missing()", "do not compile with the legacy code"),
        ("Code.Nothing()", "do not compile with the legacy code"),  # returns no value
        ("new Opaque()", "nothing to compare"),
        ("new Opaque[] { new Opaque() }", "nothing to compare"),
        ("new Func<int>(() => 1)", "cannot be recorded"),  # not data
    ],
)
async def test_cases_that_cannot_be_recorded_are_not_blamed_on_the_candidate(call, error):
    result = await record(call)
    assert result["ok"] is None
    assert error in result["details"][0]


async def test_a_failing_dependency_is_not_blamed_on_the_candidate():
    result = await validate_sql(["CREATE TABLE broken (;"], "SELECT 1;", "SELECT 1;")
    assert result["ok"] is None
    assert "psql:setup:1: ERROR" in result["details"][1]


async def test_retries_do_not_run_the_legacy_code_again(monkeypatch):
    containers, run = [], sandbox._container

    async def counted(*arguments):
        containers.append(arguments)
        return await run(*arguments)

    monkeypatch.setattr(sandbox, "_container", counted)
    monkeypatch.setattr(sandbox, "_legacy_outputs", {})
    assert (await record("40 + 2"))["observations"] == [["returned", "42"]]
    assert (await record("40 + 2"))["observations"] == [["returned", "42"]]
    assert len(containers) == 1
