"""MCP client. The graph reaches analysis and execution only through this class."""

import os
import sys
from contextlib import AsyncExitStack

from mcp import Client, ConnectionClosedError, StdioServerParameters

# Each server gets an allowlist. Neither ever sees model API keys, and only one sees the database.
_ANALYSIS_ENV = (
    "PATH",
    "HOME",
    "LANG",
    "TMPDIR",
    "DOTNET_ROOT",
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_CONFIG",
    "SANDBOX_IMAGE",
    "SANDBOX_RUN_SECONDS",
)
_SANDBOX_ENV = (
    *_ANALYSIS_ENV,
    "SANDBOX_DATABASE_URL",
    "SANDBOX_SDK_IMAGE",
    "SANDBOX_FRAMEWORK_IMAGE",
    "SANDBOX_WORKSPACES",
    "SANDBOX_PACKAGES",
)


class ToolError(RuntimeError):
    """An MCP tool failed. This is an infrastructure problem, not a bad candidate."""


class Toolbox:
    def __init__(self, sandbox: str = "docker", workspaces: str = "") -> None:
        self._extra = {"SANDBOX_MODE": sandbox} | {"SANDBOX_WORKSPACES": workspaces}
        self._stack = AsyncExitStack()
        self._clients: dict[str, Client] = {}

    async def __aenter__(self) -> "Toolbox":
        await self._stack.__aenter__()
        try:
            await self._connect("analysis", _ANALYSIS_ENV)
            await self._connect("sandbox", _SANDBOX_ENV)
        except BaseException:
            await self._stack.__aexit__(*sys.exc_info())
            raise
        return self

    async def _connect(self, name: str, allowed: tuple[str, ...]) -> None:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", f"modernizer.servers.{name}"],
            env={key: os.environ[key] for key in allowed if key in os.environ} | self._extra,
        )
        self._clients[name] = await self._stack.enter_async_context(Client(parameters))

    async def __aexit__(self, *error) -> None:
        await self._stack.__aexit__(*error)

    async def call(self, server: str, tool: str, **arguments) -> dict:
        try:
            result = await self._clients[server].call_tool(tool, arguments)
        except ConnectionClosedError:
            raise ToolError(f"The {server} server stopped during {tool}. It may have run out of memory.") from None
        if result.is_error or result.structured_content is None:
            text = " ".join(getattr(block, "text", "") for block in result.content)
            raise ToolError(f"{server}.{tool} failed: {text}")
        return result.structured_content
