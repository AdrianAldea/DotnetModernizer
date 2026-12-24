"""Builds, tests and runs a whole solution on one .NET version.

Two containers are used. The first one restores NuGet packages. It has network access, so it receives only
project files, never source code. The second one builds and runs everything. It has no network and can only
read the packages.
"""

import base64
import io
import json
import os
import re
import shlex
import tarfile
import xml.etree.ElementTree as ElementTree
import zlib
from pathlib import Path
from typing import Any

from mcp.server import MCPServer

from .dotnet import SandboxError, execute, run_container

SDK_IMAGE = os.environ.get("SANDBOX_SDK_IMAGE", "mcr.microsoft.com/dotnet/sdk:{version}")
# .NET Framework needs Windows. Mono runs most of its programs on Linux, see docker/framework/Dockerfile.
FRAMEWORK = "framework"
FRAMEWORK_IMAGE = os.environ.get("SANDBOX_FRAMEWORK_IMAGE", "modernizer-framework")
WORKSPACES = os.environ.get("SANDBOX_WORKSPACES", "")
PACKAGES = os.environ.get("SANDBOX_PACKAGES", "modernizer-packages")  # a Docker volume
RESTORE_SECONDS = 600
SOLUTION_SECONDS = 1800
TEST_SECONDS = 600
PROGRAM_SECONDS = 60
AUTO_SECONDS = 20  # for programs that nobody asked to run; some of them wait for ever
PROGRAM_LIMIT = 5_000_000  # bytes of output; whoever prints more is seen as endless
TEXT_LIMIT = 50_000_000  # bytes per file, also while unpacking: endless output compresses very well
_LIMITS = {"memory": "4g", "disk": "3g", "processes": 1024, "output_limit": 100_000_000}
_RESTORE_SUFFIXES = {".csproj", ".vbproj", ".fsproj", ".props", ".targets", ".sln", ".slnx", ".slnf", ".nupkg"}
_RESTORE_NAMES = {"nuget.config", "global.json", "packages.lock.json"}


def _image(version: str) -> str:
    return FRAMEWORK_IMAGE if version == FRAMEWORK else SDK_IMAGE.format(version=version)


def _workspace(path: str) -> Path:
    folder = Path(path).resolve()
    if not WORKSPACES or not folder.is_relative_to(Path(WORKSPACES).resolve()) or not folder.is_dir():
        raise SandboxError(f"Not a workspace of this tool: {path}")
    return folder


def _without_sdk_pin(data: bytes) -> bytes:
    """Each container has exactly one SDK, so a pinned version would only stop the build."""
    text = re.sub(r"^\s*//.*$", "", data.decode("utf-8-sig"), flags=re.MULTILINE)
    try:
        settings = json.loads(text)
    except ValueError:
        return data
    settings.pop("sdk", None)
    return json.dumps(settings).encode()


def _pack(folder: Path, *, projects_only: bool, extra: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:

        def add(name: str, data: bytes) -> None:
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(data), 0o755 if name.endswith(".sh") else 0o644
            archive.addfile(entry, io.BytesIO(data))

        for path in sorted(folder.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            name = path.name.lower()
            if projects_only and path.suffix.lower() not in _RESTORE_SUFFIXES and name not in _RESTORE_NAMES:
                continue
            data = path.read_bytes()
            add(f"src/{path.relative_to(folder).as_posix()}", _without_sdk_pin(data) if name == "global.json" else data)
        for name, data in extra.items():
            add(name, data)
    return buffer.getvalue()


# Every result is one line: kind, name, round, exit code and the compressed text. Nothing that a program
# prints can be mistaken for such a line, because program output only appears in the last field.
_SAY = """
say() { printf '%s %s %s %s ' "$1" "$2" "$3" "$4"; head -c TEXT_LIMIT "$5" | gzip -c | base64 -w0; echo; }
cd /work/src; mkdir -p ../out
# Without a language, versions disagree about the format of dates and currencies.
export LANG=en_US.UTF-8
""".replace("TEXT_LIMIT", str(TEXT_LIMIT))


def _build_script(targets: list[str], verb: str, keep_going: bool = False) -> str:
    lines = ["failed=0"]
    for index, target in enumerate(targets):
        command = f"dotnet {verb} {shlex.quote(target)} -v q -nologo -nodeReuse:false"
        command += " -p:NuGetAudit=false -clp:NoSummary"
        lines += [f"{command} > ../out/build.txt 2>&1; code=$?", f"say build {index} 0 $code ../out/build.txt"]
        lines += ['[ "$code" = 0 ] || failed=1']
    return "\n".join(lines if keep_going else [*lines, '[ "$failed" = 0 ] || exit 0'])


def _framework(project: str, frameworks: dict[str, str]) -> str:
    """A project for several versions needs to be told which one to run."""
    return f" --framework {shlex.quote(frameworks[project])}" if project in frameworks else ""


def _test_script(tests: list[str], round_: int, frameworks: dict[str, str]) -> str:
    lines = []
    for index, project in enumerate(tests):
        folder = f"../out/trx-{round_}-{index}"
        lines += [
            f"timeout -k 5 {TEST_SECONDS} dotnet test {shlex.quote(project)}{_framework(project, frameworks)} "
            f"--no-build --nologo --logger trx --results-directory {folder} > ../out/test.txt 2>&1; code=$?",
            f"say test {index} {round_} $code ../out/test.txt",
            f'for file in {folder}/*.trx; do [ -f "$file" ] && say trx {index} {round_} 0 "$file"; done',
        ]
    return "\n".join(lines)


def _program_script(programs: list[dict], round_: int, frameworks: dict[str, str]) -> str:
    lines = []
    for index, program in enumerate(programs):
        if program.get("skip"):
            continue
        run = f"dotnet run --no-build --no-launch-profile --project {shlex.quote(program['project'])}"
        run += _framework(program["project"], frameworks)
        seconds = AUTO_SECONDS if program.get("auto") else PROGRAM_SECONDS
        if not program.get("requests"):
            arguments = shlex.join(program.get("args", []))
            lines += [
                # `head` limits what is stored. A program that goes on printing is stopped by the timeout.
                f"{{ {{ timeout -k 5 {seconds} {run} -- {arguments}; echo $? > ../out/code.txt; }} 2>&3 "
                f"| head -c {PROGRAM_LIMIT} > ../out/out.txt; }} 3>&1 | head -c {PROGRAM_LIMIT} > ../out/err.txt",
                "code=$(cat ../out/code.txt)",
                f"say stdout {index} {round_} $code ../out/out.txt",
                f"say stderr {index} {round_} $code ../out/err.txt",
            ]
            continue
        lines += [
            f"ASPNETCORE_URLS=http://127.0.0.1:5999 setsid {run} "
            f"> >(head -c {PROGRAM_LIMIT} > ../out/err.txt) 2>&1 & app=$!",
            "for try in $(seq 80); do (exec 3<>/dev/tcp/127.0.0.1/5999) 2>/dev/null && break; "
            'kill -0 "$app" 2>/dev/null || break; sleep 0.25; done',
        ]
        for number in range(len(program["requests"])):
            lines += [
                f"(exec 3<>/dev/tcp/127.0.0.1/5999 && cat ../requests/{index}-{number} >&3 && timeout 20 cat <&3) "
                "> ../out/response.txt 2>/dev/null; code=$?",
                f"say response {index}.{number} {round_} $code ../out/response.txt",
            ]
        lines += [
            'kill -- "-$app" 2>/dev/null; wait "$app" 2>/dev/null',
            f"say stderr {index} {round_} 0 ../out/err.txt",
        ]
    return "\n".join(lines)


def _request_bytes(request: dict) -> bytes:
    body = request.get("body")
    data = b"" if body is None else (body if isinstance(body, str) else json.dumps(body)).encode()
    headers = {"Host": "localhost", "Connection": "close", "Accept": "*/*"} | request.get("headers", {})
    if data:
        headers = {"Content-Type": "application/json"} | headers | {"Content-Length": str(len(data))}
    head = [f"{request.get('method', 'GET')} {request['path']} HTTP/1.0", *(f"{k}: {v}" for k, v in headers.items())]
    return "\r\n".join([*head, "", ""]).encode() + data


_SOURCE_FAILED = "NU1301"
_DIAGNOSTIC = re.compile(
    r"^\s*(?P<file>[^\s:][^:\n]*?)(?:\((?P<line>\d+),\d+(?:,\d+,\d+)?\))?\s*:\s*(?P<severity>error|warning)"
    r"\s*(?P<code>[A-Za-z]+\d+)?\s*:\s*(?P<message>.*?)(?:\s+\[(?P<project>[^\]]+)\])?\s*$",
    re.MULTILINE,
)


def _repeats(entry: dict, earlier: dict) -> bool:
    """MSBuild prints every message twice when a solution is built."""
    is_same_place = all(entry[key] == earlier[key] for key in ("file", "line", "code"))
    return is_same_place and earlier["message"].startswith(entry["message"])


def parse_diagnostics(output: str) -> list[dict]:
    found = []
    for match in _DIAGNOSTIC.finditer(output):
        file = match["file"].strip().replace("\\", "/")
        if file.startswith("/usr/") and match["project"]:  # reported by the SDK about a project
            file = match["project"]
        entry = {
            "file": file.removeprefix("/work/src/"),
            "line": int(match["line"] or 0),
            "severity": match["severity"],
            "code": match["code"] or "",
            "message": re.sub(r"\s*\(https?://\S+\)$", "", match["message"].strip()),
        }
        project = (match["project"] or "").split("::")[0].removeprefix("/work/src/")
        if project and entry["file"] != project and not entry["file"].startswith(project.rpartition("/")[0]):
            entry["message"] += f" (in {project})"  # a file that several projects share
        previous = found[-1] if found else None
        if previous and entry["code"] == previous["code"] and entry["message"].startswith("- "):
            # NuGet spreads one message over several lines.
            if entry["message"] not in previous["message"]:
                previous["message"] += f" {entry['message']}"
        elif not any(_repeats(entry, item) for item in found):
            found.append(entry)
    return found


def unreachable_source(diagnostics: list[dict]) -> str:
    """The message of NuGet if a package source did not answer. No change to the code can fix that."""
    return next((item["message"] for item in diagnostics if item["code"] == _SOURCE_FAILED), "")


def parse_trx(text: str) -> dict[str, dict]:
    """Return {test name: {"outcome", "message"}} from a Visual Studio test result file."""
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as error:
        raise SandboxError(f"The test results cannot be read: {error}") from None
    space = {"t": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}
    classes = {
        test.get("id"): method.get("className", "")
        for test in root.iterfind(".//t:UnitTest", space)
        if (method := test.find("t:TestMethod", space)) is not None
    }
    results = {}
    for result in root.iterfind(".//t:UnitTestResult", space):
        name = result.get("testName", "")
        owner = classes.get(result.get("testId"), "")
        full = name if not owner or name.startswith(owner) else f"{owner}.{name}"
        message = result.findtext(".//t:ErrorInfo/t:Message", "", space).strip()
        results[full] = {"outcome": result.get("outcome", ""), "message": message[:1000]}
    return results


def parse_response(raw: str) -> str:
    """Status, content type and body. Headers such as Date change with every call."""
    head, _, body = raw.replace("\r\n", "\n").partition("\n\n")
    status = re.match(r"HTTP/[\d.]+ (\d+)", head)
    if not status:
        return "no response"
    kind = re.search(r"^content-type:\s*(.+)$", head, re.IGNORECASE | re.MULTILINE)
    return f"{status[1]} {kind[1].strip() if kind else ''} {body.strip()}".strip()


def _unpack(data: str) -> str:
    unpacked = zlib.decompressobj(wbits=31).decompress(base64.b64decode(data), TEXT_LIMIT)
    return unpacked.decode("utf-8", errors="replace")


def _no_output(code: int) -> dict[str, Any]:
    return {"lines": [], "exit": code, "stderr": "", "endless": False}


def _collect(output: str, programs: list[dict]) -> dict[str, Any]:
    builds, rounds, logs = [], {}, {}
    for line in output.splitlines():
        match = re.fullmatch(r"(build|test|trx|stdout|stderr|response) (\S+) (\d) (-?\d+) (\S+)", line)
        if not match:
            raise SandboxError(f"The container printed something unexpected: {output[-1500:]}")
        kind, name, round_, code = match[1], match[2], int(match[3]), int(match[4])
        text = _unpack(match[5])
        current = rounds.setdefault(round_, {"tests": {}, "programs": {}})
        if kind == "build":
            builds.append((code, text))
        elif kind == "test":
            logs[int(name)] = (code, text)
        elif kind == "trx":
            current["tests"] |= parse_trx(text)
        elif kind == "response":
            index, number = map(int, name.split("."))
            request = programs[index]["requests"][number]
            line = f"{request.get('method', 'GET')} {request['path']} => {parse_response(text)}"
            current["programs"].setdefault(index, _no_output(0))["lines"].append(line)
        else:
            entry = current["programs"].setdefault(int(name), _no_output(code))
            if kind == "stdout":
                entry["endless"] = len(text) >= PROGRAM_LIMIT
                entry["lines"] = [] if entry["endless"] else text.splitlines()
            else:
                entry["stderr"] = text[-3000:]
    return {"builds": builds, "rounds": rounds, "logs": logs}


async def _prepare_packages(image: str) -> str:
    """Create the package volume. A container cannot write to a new volume unless it owns it."""
    code, _ = await execute(["docker", "volume", "inspect", PACKAGES], seconds=20)
    if code != 0:
        await execute(["docker", "volume", "create", PACKAGES], seconds=20)
        own = ["docker", "run", "--rm", "--network", "none", "--user", "0:0", "--cap-drop", "ALL", "--cap-add", "CHOWN"]
        own += ["--volume", f"{PACKAGES}:/packages", "--entrypoint", "chown", image, "65532:65532", "/packages"]
        code, output = await execute(own, seconds=60)
        if code != 0:
            raise SandboxError(f"Cannot prepare the package cache: {output.strip()[-500:]}")
    return PACKAGES


async def check_sdks(versions: list[str]) -> dict[str, Any]:
    """Return the commands that download missing SDK images."""
    missing = []
    for version in versions:
        image = _image(version)
        try:
            code, _ = await execute(["docker", "image", "inspect", image], seconds=20)
        except FileNotFoundError:
            raise SandboxError("Docker is not installed. Upgrades need it to run two .NET versions.") from None
        if code != 0:
            build = f"docker build --tag {image} docker/framework"
            missing.append(build if version == FRAMEWORK else f"docker pull {image}")
    return {"missing": missing}


async def run_solution(
    workspace: str,
    version: str,
    targets: list[str],
    tests: list[str],
    programs: list[dict[str, Any]],
    restore: bool = True,
    rounds: int = 1,
    frameworks: dict[str, str] | None = None,
    roll_forward: bool = False,
    keep_going: bool = False,
) -> dict[str, Any]:
    """Build `targets` with the SDK `version`, then run the test projects and programs `rounds` times.

    `version` is "framework" for .NET Framework. `frameworks` says which target framework to run for projects
    with several. `roll_forward` runs programs of an older version for which no SDK is available. With
    `keep_going`, everything that builds is run, even if other projects do not build.
    """
    folder, image, frameworks = _workspace(workspace), _image(version), frameworks or {}
    volume = await _prepare_packages(image)
    if restore:
        script = f"export NUGET_PACKAGES=/packages\n{_SAY}{_build_script(targets, 'restore')}"
        _, output = await run_container(
            image, script, stdin=_pack(folder, projects_only=True, extra={}), seconds=RESTORE_SECONDS,
            shell="bash", network=True, volume=f"{volume}:/packages", **_LIMITS,
        )  # fmt: skip
        result = _summary(_collect(output, programs), 0)
        if reason := unreachable_source(result["diagnostics"]):
            raise SandboxError(
                f"NuGet packages could not be downloaded, so nothing was built. {reason} "
                "Check the connection and the package sources, then continue the run."
            )
        if not result["built"] and not keep_going:
            return result | {"stage": "restore"}

    parts = ["export NUGET_PACKAGES=/packages", _SAY, _build_script(targets, "build", keep_going)]
    if roll_forward:  # the first name is for .NET Core 2.1, and the second one for later versions
        parts.insert(0, "export DOTNET_ROLL_FORWARD_ON_NO_CANDIDATE_FX=2 DOTNET_ROLL_FORWARD=Major")
    for round_ in range(1, rounds + 1):
        parts += [_test_script(tests, round_, frameworks), _program_script(programs, round_, frameworks)]
    requests = {
        f"requests/{index}-{number}": _request_bytes(request)
        for index, program in enumerate(programs)
        for number, request in enumerate(program.get("requests", []))
    }
    _, output = await run_container(
        image, "\n".join(parts), stdin=_pack(folder, projects_only=False, extra=requests), seconds=SOLUTION_SECONDS,
        shell="bash", volume=f"{volume}:/packages:ro", **_LIMITS,
    )  # fmt: skip
    return _summary(_collect(output, programs), rounds, keep_going) | {"stage": "build"}


def _summary(collected: dict[str, Any], rounds: int, keep_going: bool = False) -> dict[str, Any]:
    if not collected["builds"]:
        raise SandboxError("The container stopped before the build. It may have run out of memory or time.")
    text = "\n".join(text for _, text in collected["builds"])
    built = all(code == 0 for code, _ in collected["builds"])
    diagnostics = parse_diagnostics(text)
    return {
        "built": built,
        "diagnostics": diagnostics,
        "output": "" if built or any(item["severity"] == "error" for item in diagnostics) else text[-3000:],
        # MCP results are JSON, so program numbers become text.
        "rounds": [_round(collected["rounds"].get(number)) for number in range(1, rounds + 1)]
        if built or keep_going
        else [],
        "test_logs": {
            str(index): {"exit": code, "text": text[-3000:]} for index, (code, text) in collected["logs"].items()
        },
    }


def _round(result: dict | None) -> dict[str, Any]:
    """A library without tests or programs builds, but has nothing to report."""
    result = result or {"tests": {}, "programs": {}}
    return {"tests": result["tests"], "programs": {str(key): value for key, value in result["programs"].items()}}


def register(server: MCPServer) -> None:
    server.tool()(check_sdks)
    server.tool()(run_solution)
