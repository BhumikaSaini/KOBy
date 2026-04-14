"""KOBy MCP package.

Exposes the public surface area that other backend modules use:

  - ``get_mcp_client`` / ``MCPClient`` — the singleton client that agents
    call to invoke MCP tools.  Imported by agents via
    ``from backend.mcp import get_mcp_client``.

  - ``MCPError`` — the typed error model returned by all tool
    implementations when a resource is missing or parameters are invalid.

  - ``get_state_manager`` / ``init_state_manager`` — the in-memory state
    manager used by the MCP server.  Not imported by agents (agents use
    the client); exposed here for the FastAPI startup handler and tests.

Agents must NOT import from ``backend.mcp.server`` directly.  They always
go through the client interface.
"""

from backend.mcp.client import MCPClient, MCPSubprocessError, get_mcp_client
from backend.mcp.cluster_state import (
    MCPError,
    get_state_manager,
    init_state_manager,
)

__all__ = [
    "MCPClient",
    "MCPError",
    "MCPSubprocessError",
    "get_mcp_client",
    "get_state_manager",
    "init_state_manager",
]
