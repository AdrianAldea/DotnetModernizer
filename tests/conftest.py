"""Chooses the sandbox for tests: docker if the image is present, else a local .NET SDK, else skip."""

import asyncio
import json
import os
import shutil
import subprocess
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from modernizer.tools import Toolbox
from modernizer.upgrade import nuget

IMAGE = os.environ.get("SANDBOX_IMAGE", "mcr.microsoft.com/dotnet/sdk:10.0")


def _docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True).returncode == 0


DOCKER = _docker_ready()


@pytest.fixture(scope="session")
def sandbox() -> str:
    if DOCKER:
        return "docker"
    if shutil.which("dotnet"):
        return "local"
    pytest.skip(f"needs the image {IMAGE} or the .NET 10 SDK")


@pytest.fixture
def docker_sandbox() -> str:
    if not DOCKER:
        pytest.skip(f"needs the image {IMAGE}")
    return "docker"


@pytest.fixture
def database() -> str:
    if url := os.environ.get("SANDBOX_DATABASE_URL"):
        return url
    pytest.skip("needs SANDBOX_DATABASE_URL")


@pytest.fixture(scope="session")
def analyze(sandbox):
    """Analyze C# files given as {file: source}. Repeated calls are answered from memory."""
    known = {}

    def run(files: dict[str, str]) -> dict[str, dict]:
        key = tuple(sorted(files.items()))
        if key not in known:

            async def call():
                async with Toolbox(sandbox) as tools:
                    return await tools.call("analysis", "analyze_csharp", projects={"": files})

            known[key] = asyncio.run(call())[""]
        return known[key]

    return run


@pytest.fixture
def sdks(docker_sandbox):
    """Call it with the .NET versions that a test needs."""
    template = os.environ.get("SANDBOX_SDK_IMAGE", "mcr.microsoft.com/dotnet/sdk:{version}")
    framework = os.environ.get("SANDBOX_FRAMEWORK_IMAGE", "modernizer-framework")

    def need(*versions: str) -> None:
        for version in versions:
            image = framework if version == "framework" else template.format(version=version)
            if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode:
                pytest.skip(f"needs the image {image}")

    return need


def pack(folder: Path, name: str, version: str, files: dict[str, bytes | str]) -> None:
    """Write a NuGet package."""
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(folder / f"{name}.{version}.nupkg", "w") as archive:
        archive.writestr(
            f"{name}.nuspec",
            '<?xml version="1.0"?><package xmlns="http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd"><metadata>'
            f"<id>{name}</id><version>{version}</version><authors>a</authors><description>d</description>"
            "</metadata></package>",
        )
        for path, content in files.items():
            archive.writestr(path, content)


LOCAL_FEED = '<configuration><packageSources><clear /><add key="local" value="feed" /></packageSources></configuration>'


@pytest.fixture
def without_nuget(monkeypatch):
    """The newest version on nuget.org changes and is not in the feed of the test, so the lookup must not find it."""
    monkeypatch.setattr(nuget, "_URL", "http://127.0.0.1:9/{id}")


@pytest.fixture(scope="session")
def configuration_manager(sandbox) -> bytes:
    """The assembly of the package System.Configuration.ConfigurationManager, which every SDK contains."""
    name = "System.Configuration.ConfigurationManager.dll"
    command = ["docker", "run", "--rm", "--network", "none", "--entrypoint", "sh", IMAGE, "-c"]
    command += [f'cat "$(dirname "$(readlink -f "$(command -v dotnet)")")"/sdk/*/{name}']
    return subprocess.run(command, capture_output=True, check=True).stdout


@pytest.fixture
def anthropic_api(monkeypatch):
    """A local server that speaks the Anthropic wire format.

    Call it with a function that gets (question, answer schema) and returns the answer. It returns the
    list of received requests.
    """
    pytest.importorskip("langchain_anthropic")
    servers = []

    def start(answer):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append(body)
                content = body["messages"][0]["content"]
                question = json.loads(content if isinstance(content, str) else content[0]["text"])
                result = answer(question, body["output_config"]["format"]["schema"])
                message = {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "model": body["model"],
                    "content": [{"type": "text", "text": result if isinstance(result, str) else json.dumps(result)}],
                    "stop_reason": "end_turn",
                    "stop_sequence": None,
                    "usage": {"input_tokens": 100, "output_tokens": 10},
                }
                data = json.dumps(message).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *arguments):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
        monkeypatch.setenv("ANTHROPIC_API_URL", f"http://127.0.0.1:{server.server_port}")
        monkeypatch.setenv("NO_PROXY", "127.0.0.1")
        return requests

    yield start
    for server in servers:
        server.shutdown()
