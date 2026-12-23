"""MCP client. The graph reaches analysis and execution only through this class."""

import os
import sys
from contextlib import AsyncExitStack

from mcp import Client, StdioServerParameters

# The sandbox runs generated code, so it gets an allowlist and never sees model API keys.
_SANDBOX_ENV = ("PATH", "HOME", "LANG", "TMPDIR", "DOTNET_ROOT", "NUGET_PACKAGES", "SANDBOX_DATABASE_URL")


class ToolError(RuntimeError):
    """An MCP tool failed. This is an infrastructure problem, not a bad candidate."""


class Toolbox:
    def __init__(self) -> None:
        self._stack = AsyncExitStack()
        self._clients: dict[str, Client] = {}

    async def __aenter__(self) -> "Toolbox":
        await self._stack.__aenter__()
        try:
            for name in ("analysis", "sandbox"):
                keys = _SANDBOX_ENV if name == "sandbox" else ("PATH", "HOME")
                parameters = StdioServerParameters(
                    command=sys.executable,
                    args=["-m", f"modernizer.servers.{name}"],
                    env={key: os.environ[key] for key in keys if key in os.environ},
                )
                self._clients[name] = await self._stack.enter_async_context(Client(parameters))
        except BaseException:
            await self._stack.__aexit__(*sys.exc_info())
            raise
        return self

    async def __aexit__(self, *error) -> None:
        await self._stack.__aexit__(*error)

    async def call(self, server: str, tool: str, **arguments) -> dict:
        result = await self._clients[server].call_tool(tool, arguments)
        if result.is_error or result.structured_content is None:
            text = " ".join(getattr(block, "text", "") for block in result.content)
            raise ToolError(f"{server}.{tool} failed: {text}")
        return result.structured_content
