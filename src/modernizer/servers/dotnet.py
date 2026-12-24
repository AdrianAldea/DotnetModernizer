"""Runs the .NET SDK for the MCP servers.

SANDBOX_MODE=docker (default) uses a fresh container for every call, without network, host files,
privileges or secrets. SANDBOX_MODE=local runs as the current user, for trusted code only.
"""

import asyncio
import io
import os
import re
import signal
import tarfile
import tempfile
import uuid
from contextlib import suppress
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError

MODE = os.environ.get("SANDBOX_MODE", "docker")
IMAGE = os.environ.get("SANDBOX_IMAGE", "mcr.microsoft.com/dotnet/sdk:10.0")
RUN_SECONDS = int(os.environ.get("SANDBOX_RUN_SECONDS", "30"))
BUILD_SECONDS = 180
OUTPUT_LIMIT = 8_000_000
BUILD_FAILED = 64
TIMED_OUT = 124

_ENV = {
    "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
    "DOTNET_NOLOGO": "1",
    "DOTNET_CLI_UI_LANGUAGE": "en",
    "MSBUILDDISABLENODEREUSE": "1",
}
_USERS = Path(__file__).with_name("passwd").resolve()
_BUILD = f"dotnet build -nologo -v q -o artifacts >build.log 2>&1 || {{ cat build.log; exit {BUILD_FAILED}; }}"
_RUN = "exec timeout -k 1 {seconds} dotnet artifacts/{program}"


class SandboxError(ToolError):
    """The sandbox itself is not usable. Never a verdict on the candidate.

    It extends ToolError because the MCP SDK hides the message of every other exception.
    """


def _kill(process: asyncio.subprocess.Process) -> None:
    """Stop the process and its children. Windows has no process groups, so there only the process itself stops."""
    if os.name == "nt":
        process.kill()
    else:
        os.killpg(process.pid, signal.SIGKILL)


async def execute(
    command: list[str], *, seconds: int, stdin: bytes = b"", output_limit: int = OUTPUT_LIMIT, **options
) -> tuple[int, str]:
    """Run a process with a time limit and an output limit."""
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
        **options,
    )

    async def feed() -> None:
        with suppress(BrokenPipeError, ConnectionResetError):
            process.stdin.write(stdin)
            await process.stdin.drain()
        process.stdin.close()

    async def read() -> bytes | None:
        data = bytearray()
        while chunk := await process.stdout.read(65536):
            data += chunk
            if len(data) > output_limit:
                return None
        await process.wait()
        return bytes(data)

    problem = f"Printed more than {output_limit} bytes."
    try:
        async with asyncio.timeout(seconds):
            _, output = await asyncio.gather(feed(), read())
        if output is not None:
            return process.returncode, output.decode(errors="replace")
    except TimeoutError:
        problem = f"Timed out after {seconds} seconds."
    finally:
        with suppress(ProcessLookupError):
            _kill(process)
    return -1, problem


def _archive(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, content in files.items():
            data = content.encode()
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    return buffer.getvalue()


async def dotnet(files: dict[str, str], program: str = "", run_seconds: int = RUN_SECONDS) -> tuple[int, str]:
    """Build a project and optionally run it. Returns the exit code and the output."""
    for name in files:
        if not all(re.fullmatch(r"\w[\w.\- ]*", part) for part in name.split("/")):
            raise SandboxError(f"Unsafe file path: {name}")
    script = f"{_BUILD}; {_RUN.format(program=program, seconds=run_seconds)}" if program else _BUILD
    seconds = BUILD_SECONDS + run_seconds

    if MODE == "local":
        env = {key: value for key, value in os.environ.items() if not key.startswith("SANDBOX_")}
        with tempfile.TemporaryDirectory() as directory:
            for name, content in files.items():
                path = Path(directory, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            return await execute(["sh", "-c", script], seconds=seconds, cwd=directory, env=env | _ENV)

    return await run_container(IMAGE, script, stdin=_archive(files), seconds=seconds)


async def run_container(
    image: str,
    script: str,
    *,
    stdin: bytes,
    seconds: int,
    shell: str = "sh",
    memory: str = "2g",
    disk: str = "256m",
    processes: int = 256,
    network: bool = False,
    volume: str = "",
    output_limit: int = OUTPUT_LIMIT,
) -> tuple[int, str]:
    """Unpack `stdin` into /work and run `script` there, without privileges and, by default, without network."""
    name = f"modernizer-{uuid.uuid4().hex[:12]}"
    command = ["docker", "run", "--rm", "--interactive", "--pull", "never", "--name", name]
    command += ["--network", "bridge" if network else "none", "--user", "65532:65532", "--read-only"]
    command += ["--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--log-driver", "none"]
    command += ["--cpus", "2", "--memory", memory, "--memory-swap", memory, "--pids-limit", str(processes)]
    for path in ("/work", "/tmp"):
        command += ["--tmpfs", f"{path}:rw,exec,nosuid,nodev,size={disk},mode=1777"]
    if volume:
        command += ["--volume", volume]
    for key, value in (_ENV | {"HOME": "/tmp/home"}).items():
        command += ["--env", f"{key}={value}"]
    # .NET 8 looks up the current user and fails without an entry that names a usable home folder.
    command += ["--volume", f"{_USERS}:/etc/passwd:ro"]
    unpack = "mkdir -p /tmp/home && tar -xf - && "
    command += ["--workdir", "/work", "--entrypoint", shell, image, "-c", unpack + f"{{ {script}\n}}"]
    try:
        code, output = await execute(command, seconds=seconds, stdin=stdin, output_limit=output_limit)
    finally:
        # Killing the docker client does not stop the container.
        await execute(["docker", "rm", "--force", name], seconds=20)
    if code == 125:  # docker's own failures; the candidate cannot run before this point
        raise SandboxError(f"docker run failed: {output.strip()[-1000:]}")
    return code, output


def compiler_errors(output: str) -> list[str]:
    errors = re.findall(r"([\w.-]+\(\d+,\d+\): error \w+: .*?)(?: \[|$)", output, re.MULTILINE)
    return sorted(set(errors)) or [output.strip()[-2000:] or "The build failed without output."]
