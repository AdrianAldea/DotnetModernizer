"""Proves the notes in knowledge/upgrade with real SDKs. A wrong note would mislead the model.

The programs print one line per claim. Below, each claim lists the first version of every new result, so
{"2.1": "0.3", "3.1": "0.30000000000000004"} means that 2.1 gives 0.3, and 3.1 and all later ones do not.
"""

import shutil
from pathlib import Path

import pytest

from modernizer.tools import Toolbox

ROOT = Path(__file__).parents[1]
MIN = "-2147483648"
UNSUPPORTED = "PlatformNotSupportedException"

# Uses only what .NET Framework and all later versions have.
CLASSIC_VERSIONS = ["framework", "2.1", "3.1", "5.0", "6.0", "7.0", "8.0", "9.0", "10.0", "11.0"]
CLASSIC = {
    "number-format": {"framework": "0.3", "3.1": "0.30000000000000004"},
    "number-format in text": {"framework": "0.3", "3.1": "0.30000000000000004"},
    "number-format fix": {"framework": "0.3"},
    "number-format minus zero": {"framework": "0", "3.1": "-0"},
    "number-format small r": {"framework": "1E+300 1E+300", "3.1": "1e+300 1E+300"},
    "number-rounding": {"framework": "2.68", "3.1": "2.67"},
    "number-rounding fix": {"framework": "2.68"},
    "number-rounding middle": {"framework": "0.13 3", "3.1": "0.12 2"},
    "number-rounding decimal": {"framework": "2.68"},
    "number-parsing": {"framework": "OverflowException", "3.1": "Infinity"},
    "number-parsing try": {"framework": "False", "3.1": "True"},
    "code-pages": {"framework": "Windows-1252", "2.1": "NotSupportedException"},
    "code-pages fix": {"3.1": "windows-1252"},
    "default-encoding": {"3.1": "utf-8"},
    "delegate-begin-invoke": {"framework": "8", "2.1": UNSUPPORTED},
    "app-domains": {"framework": "second", "2.1": UNSUPPORTED},
    "thread-abort": {"framework": "aborted", "2.1": UNSUPPORTED},
    "process-start": {"framework": "True", "2.1": "False"},
    "current-principal": {"framework": "a principal", "2.1": "null"},
    "db-provider-factories": {"framework": "SqlClientFactory", "2.1": "ArgumentException"},
    "small-integers": {"framework": "112", "11.0": "255"},
    "small-integers short": {"framework": "4464", "11.0": "32767"},
    "small-integers fix": {"framework": "112"},
    # On Windows, the new order came with .NET 5. On Linux, .NET always used ICU.
    "text-order": {"framework": "ab a-b aB coop co-op", "2.1": "a-b ab aB co-op coop"},
    "text-order sharp s": {"framework": "True", "2.1": "False"},
    "text-order ordinal": {"framework": "a-b aB ab"},
}

WEB_VERSIONS = ["2.1", "3.1", "5.0", "6.0", "8.0", "10.0", "11.0"]
WEB = {
    "mvc-routing": {"2.1": "200 thing 1", "3.1": "InvalidOperationException"},
    "mvc-routing fix": {"2.1": "200 thing 1"},
    "mvc-json text": {"2.1": '200 {"text":"Müller & Söhne <x>"}'},
    "mvc-json date": {"2.1": '200 {"at":"2020-01-31T10:00:00.12"}'},
    "mvc-json keys": {"2.1": '200 {"FirstKey":1}'},
    "mvc-json fields": {"2.1": '200 {"name":"x"}', "3.1": "200 {}"},
    "mvc-json number": {"2.1": '200 {"price":10.0,"ratio":2.0}', "3.1": '200 {"price":10,"ratio":2}'},
    "mvc-json-numbers": {"2.1": '200 {"count":5}', "3.1": '200 {"count":-1}', "5.0": '200 {"count":5}'},
    "mvc-json-numbers fix": {"5.0": '200 {"count":-1}'},
    "mvc-dates": {"2.1": '200 {"at":"2022-03-01T08:00:00+00:00"}', "5.0": '200 {"at":"2022-03-01T08:00:00Z"}'},
    "mvc-dates fix": {"5.0": '200 {"at":"2022-03-01T08:00:00+00:00"}'},
    "synchronous-io": {"2.1": "200 body", "3.1": "200 InvalidOperationException"},
}

LINQ_6 = "MinBy MaxBy DistinctBy UnionBy IntersectBy ExceptBy Chunk"
MODERN_VERSIONS = ["6.0", "7.0", "8.0", "9.0", "10.0", "11.0"]
MODERN = {
    "float-to-integer": {"6.0": MIN, "9.0": "2147483647"},
    "float-to-integer NaN": {"6.0": MIN, "9.0": "0"},
    "float-to-integer fix": {"6.0": MIN},
    "documents-folder is home": {"6.0": "True", "8.0": "False"},
    "span-in-expression": {"6.0": "True", "10.0": "ArgumentException"},
    "span-in-expression fix": {"6.0": "True"},
    "password-derivation": {"6.0": "3B6D62C73216E9B8"},
    "password-derivation fix": {"6.0": "3B6D62C73216E9B8"},
    "configuration-null": {"6.0": "empty", "10.0": "null"},
    "configuration-arrays": {"6.0": "1,0,3", "7.0": "1,3"},
    "container-validation": {"6.0": "built", "9.0": "AggregateException"},
    "background-service": {"6.0": "first part, started", "10.0": "started, first part"},
    "buffered-write flushes": {"6.0": "2", "10.0": "0"},
    "binary-formatter NaN": {"6.0": "ArgumentException"},
    "binary-formatter fix": {"6.0": "NaN -Infinity 1.5"},
    "own-extension-methods numbers": {"6.0": "InvalidOperationException"},
    "own-extension-methods texts": {"6.0": "null"},
    "own-extension-methods names": {
        "6.0": LINQ_6,
        "9.0": f"{LINQ_6} CountBy AggregateBy Index",
        "10.0": f"{LINQ_6} CountBy AggregateBy Index LeftJoin RightJoin Shuffle",
    },
    "culture-search": {"6.0": "0"},
    "date-parsing": {"6.0": "False", "11.0": "ArgumentException"},
    "decimal-conversion": {"6.0": "0.123456789012346", "11.0": "0.1234567890123456773698862321"},
    "decimal-conversion fix": {"6.0": "0.123456789012346"},
    "double-rounding": {"6.0": "2.68", "11.0": "2.67"},
    "double-rounding fix": {"6.0": "2.68"},
    "json-names": {"8.0": '{"$type":"circle","$type":"x"}', "10.0": "InvalidOperationException"},
    "http-client-handler": {"8.0": "HttpClientHandler", "9.0": "SocketsHttpHandler"},
}
PROGRAMS = {
    "claims-classic": (CLASSIC, CLASSIC_VERSIONS),
    "claims-web": (WEB, WEB_VERSIONS),
    "claims": (MODERN, MODERN_VERSIONS),
}


def expected(claims: dict, versions: list[str], version: str) -> dict[str, str]:
    earlier = versions[: versions.index(version) + 1]
    found = {name: [results[item] for item in earlier if item in results] for name, results in claims.items()}
    return {name: values[-1] for name, values in found.items() if values}


async def run(folder: Path, program: str, version: str) -> list[dict[str, str]]:
    """Print the claims twice on one version."""
    shutil.copytree(ROOT / "tests" / program, folder / program)
    project = folder / program / "Claims.csproj"
    name = (
        "net48" if version == "framework" else f"net{'coreapp' if version < '5' and version[1] == '.' else ''}{version}"
    )
    text = project.read_text()
    old = text.split("<TargetFramework>")[1].split("<")[0]
    project.write_text(text.replace(f"<TargetFramework>{old}<", f"<TargetFramework>{name}<"))
    async with Toolbox("docker", str(folder)) as tools:
        result = await tools.call(
            "sandbox",
            "run_solution",
            workspace=str(project.parent),
            version=version,
            targets=["Claims.csproj"],
            tests=[],
            programs=[{"project": "Claims.csproj"}],
            rounds=2,
        )
    assert result["built"], result["diagnostics"]
    rounds = [item["programs"]["0"]["lines"] for item in result["rounds"]]
    return [dict(line.split(": ", 1) for line in lines if ": " in line) for lines in rounds]


@pytest.mark.parametrize(
    ("program", "version"), [(name, version) for name, (_, versions) in PROGRAMS.items() for version in versions]
)
async def test_notes_are_true(tmp_path, sdks, program, version):
    sdks(version)
    first, second = await run(tmp_path, program, version)
    claims, versions = PROGRAMS[program]
    wanted = expected(claims, versions, version)
    assert {name: value for name, value in first.items() if name in claims} == wanted
    if program == "claims-classic":
        is_stable = first["string-hash"] == second["string-hash"]
        assert is_stable == (version == "framework"), "string-hash"


def test_every_claim_belongs_to_a_note():
    notes = {path.stem for path in (ROOT / "knowledge/upgrade").glob("*.md")}
    assert {name.split()[0] for claims, _ in PROGRAMS.values() for name in claims} <= notes
