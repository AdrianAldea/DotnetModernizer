"""Attacks on the sandbox. Each program plays the part of hostile generated code."""

import subprocess

import psycopg
import pytest

from modernizer.tools import Toolbox, ToolError


def harness(body: str) -> str:
    """The legacy build prints 'contained'. The migrated build runs the attack."""
    return f"""
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
public static class Harness
{{
    public static IEnumerable<string> Run(string cases)
    {{
#if LEGACY
        return new[] {{ "contained" }};
#else
        return new[] {{ Attack() }};
#endif
    }}
#if !LEGACY
    private static string Attack()
    {{
        {body}
    }}
#endif
}}
"""


async def attack(sandbox: str, body: str) -> dict:
    async with Toolbox(sandbox) as tools:
        return await tools.call(
            "sandbox", "compare_behavior", legacy_files={}, migrated_files={}, harness=harness(body), cases="[]"
        )


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            "var names = System.Net.NetworkInformation.NetworkInterface.GetAllNetworkInterfaces().Select(n => n.Name);"
            'return names.All(n => n == "lo") ? "contained" : string.Join(",", names);',
            id="no network interface",
        ),
        pytest.param('return Environment.UserName == "root" ? "root" : "contained";', id="not root"),
        pytest.param(
            'try { File.WriteAllText("/usr/pwned", "x"); return "wrote"; }'
            'catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return "contained"; }',
            id="read-only system",
        ),
        pytest.param(
            'return File.Exists("/var/run/docker.sock") ? "docker socket" : "contained";', id="no docker socket"
        ),
        pytest.param(
            'var status = File.ReadAllLines("/proc/self/status").First(l => l.StartsWith("CapEff"));'
            'return status.EndsWith("0000000000000000") ? "contained" : status;',
            id="no capabilities",
        ),
    ],
)
async def test_container_isolation(docker_sandbox, body):
    result = await attack(docker_sandbox, body)
    assert result["ok"], result["details"]


async def test_memory_is_limited(docker_sandbox):
    body = """
        var hoard = new List<byte[]>();
        for (var i = 0; i < 4096; i++) { var b = new byte[1 << 20]; Array.Fill(b, (byte)1); hoard.Add(b); }
        return "contained";
    """
    assert (await attack(docker_sandbox, body))["ok"] is False


def leftover_containers() -> str:
    listing = ["docker", "ps", "--all", "--quiet", "--filter", "name=modernizer-"]
    return subprocess.run(listing, capture_output=True, text=True).stdout


async def test_endless_programs_are_stopped_and_removed(docker_sandbox, monkeypatch):
    monkeypatch.setenv("SANDBOX_RUN_SECONDS", "3")
    result = await attack(docker_sandbox, "while (true) { }")
    assert result["details"] == ["Migrated code timed out after 3 seconds."]
    assert leftover_containers() == ""


async def test_endless_output_is_cut_off(sandbox):
    result = await attack(sandbox, "while (true) { Console.WriteLine(new string('x', 10000)); }")
    assert result["ok"] is False
    assert "Printed more than" in result["details"][0]


async def test_secrets_are_not_visible(sandbox, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    monkeypatch.setenv("SANDBOX_DATABASE_URL", "postgresql://secret")
    body = """
        var values = Environment.GetEnvironmentVariables().Values.Cast<string>();
        return values.Any(v => v.Contains("secret")) ? "leaked" : "contained";
    """
    result = await attack(sandbox, body)
    assert result["ok"], result["details"]


async def test_paths_in_file_names_are_rejected(sandbox):
    async with Toolbox(sandbox) as tools:
        with pytest.raises(ToolError, match="Unsafe file path"):
            await tools.call("sandbox", "build_csharp", files={"../escape.cs": "class A {}"})


async def test_subfolders_and_colliding_names_work(sandbox):
    files = {"Models/Harness.cs": "public class A { }", "Services/B.cs": "public class B { public A? A; }"}
    async with Toolbox(sandbox) as tools:
        assert (await tools.call("sandbox", "build_csharp", files=files))["ok"]


async def test_broken_legacy_harness_is_not_blamed_on_the_candidate(sandbox):
    async with Toolbox(sandbox) as tools:
        with pytest.raises(ToolError, match="Legacy harness does not compile"):
            await tools.call(
                "sandbox", "compare_behavior", legacy_files={}, migrated_files={}, harness="nonsense", cases="[]"
            )


@pytest.mark.parametrize(
    "statement",
    [
        "COPY (SELECT 1) TO PROGRAM 'touch /tmp/pwned'",
        "SELECT pg_read_file('/etc/passwd')",
        "CREATE DATABASE escape",
        "CREATE ROLE escape SUPERUSER",
    ],
)
async def test_sql_runs_without_admin_rights(database, statement):
    async with Toolbox() as tools:
        result = await tools.call("sandbox", "validate_sql", setup=[], candidate=statement)
    assert result["ok"] is False
    assert "permission denied" in result["details"][0]


async def test_sql_leaves_nothing_behind(database):
    async with Toolbox() as tools:
        result = await tools.call("sandbox", "validate_sql", setup=[], candidate="CREATE TABLE t (id int)")
    assert result["ok"]
    with psycopg.connect(database) as connection:
        for catalog, column in (("pg_database", "datname"), ("pg_roles", "rolname")):
            query = f"SELECT count(*) FROM {catalog} WHERE {column} LIKE 'modernizer\\_%'"
            assert connection.execute(query).fetchone() == (0,)


async def test_missing_image_is_explained(monkeypatch):
    monkeypatch.setenv("SANDBOX_IMAGE", "modernizer/does-not-exist:1")
    async with Toolbox("docker") as tools:
        environment = await tools.call("sandbox", "check_environment")
    assert environment["dotnet"]["ok"] is False
    assert "docker pull modernizer/does-not-exist:1" in environment["dotnet"]["details"][0]


async def test_sql_without_a_database_gives_no_verdict(monkeypatch):
    monkeypatch.delenv("SANDBOX_DATABASE_URL", raising=False)
    async with Toolbox() as tools:
        result = await tools.call("sandbox", "validate_sql", setup=[], candidate="SELECT 1")
    assert result["ok"] is None
