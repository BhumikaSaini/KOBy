"""MCP client singleton for the KOBy backend.

Spawns the MCP server as a subprocess (stdio transport) and keeps a
persistent ClientSession open for the lifetime of the FastAPI process.
Agents call get_mcp_client().call_tool(name, params) — they never import
from mcp/server.py directly.

Subprocess crash policy: fail fast — raise MCPSubprocessError immediately
on any transport or session error. No retries.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from contextlib import AsyncExitStack

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

logger = logging.getLogger(__name__)


class MCPSubprocessError(RuntimeError):
    """Raised when the MCP server subprocess fails or returns an error.

    Attributes:
        tool_name: Name of the tool being called (when applicable).
        detail: Human-readable reason for the failure.
    """

    def __init__(self, detail: str, tool_name: str | None = None) -> None:
        self.tool_name = tool_name
        self.detail = detail
        super().__init__(f"MCP subprocess error: {detail}")


class MCPClient:
    """Persistent MCP client that manages the server subprocess.

    A single instance lives for the FastAPI process lifetime, created via
    get_mcp_client(). Owns the subprocess and the ClientSession over stdio.
    """

    def __init__(self) -> None:
        self._session: ClientSession | None = None
        self._exit_stack: AsyncExitStack | None = None

    async def start(self) -> None:
        """Spawn the MCP server subprocess and establish a session."""
        if self._session is not None:
            logger.warning("MCPClient.start() called while already running; ignoring.")
            return

        server_params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "backend.mcp.server"],
            env={**os.environ},
        )

        self._exit_stack = AsyncExitStack()
        try:
            read_stream, write_stream = await self._exit_stack.enter_async_context(
                stdio_client(server_params)
            )
            self._session = await self._exit_stack.enter_async_context(
                ClientSession(read_stream, write_stream)
            )
            await self._session.initialize()
            logger.info("MCPClient: server subprocess started and session initialised.")
        except Exception as exc:
            await self._exit_stack.aclose()
            self._exit_stack = None
            self._session = None
            raise MCPSubprocessError(
                detail=f"Failed to start MCP server subprocess: {exc}"
            ) from exc

    async def stop(self) -> None:
        """Shut down the session and terminate the server subprocess."""
        if self._exit_stack is not None:
            await self._exit_stack.aclose()
            self._exit_stack = None
            self._session = None
            logger.info("MCPClient: session closed and subprocess terminated.")

    async def call_tool(self, name: str, params: dict) -> dict:
        """Call a named MCP tool and return the parsed result dict.

        Returns a dict. If the tool returned an error payload the dict will
        contain {"error": True, "code": …, "message": …}.

        Raises:
            MCPSubprocessError: If the client is not running, subprocess
                has crashed, or the MCP protocol returns an error flag.
        """
        if self._session is None:
            raise MCPSubprocessError(
                detail="MCPClient is not running. Call start() first.",
                tool_name=name,
            )

        logger.debug("MCPClient.call_tool: %s params=%s", name, params)

        try:
            call_result = await self._session.call_tool(name, arguments=params)
        except Exception as exc:
            raise MCPSubprocessError(
                detail=f"Transport error calling tool {name!r}: {exc}",
                tool_name=name,
            ) from exc

        # MCP protocol-level error — distinct from an MCPError return value
        # which arrives as normal TextContent.
        if call_result.isError:
            raw_text = _extract_text(call_result.content)
            raise MCPSubprocessError(
                detail=f"MCP server reported error for tool {name!r}: {raw_text}",
                tool_name=name,
            )

        raw_text = _extract_text(call_result.content)
        if not raw_text:
            logger.warning("MCPClient: tool %r returned empty content.", name)
            return {}

        try:
            return json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise MCPSubprocessError(
                detail=f"Tool {name!r} returned non-JSON content: {raw_text[:200]!r}",
                tool_name=name,
            ) from exc


def _extract_text(content: list) -> str:
    """Return the text payload from the first text block in an MCP result."""
    for block in content:
        if hasattr(block, "text"):
            return block.text
    return ""


_client: MCPClient | None = None


def get_mcp_client() -> MCPClient:
    """Return the module-level MCPClient singleton, creating it on first call."""
    global _client
    if _client is None:
        _client = MCPClient()
    return _client
