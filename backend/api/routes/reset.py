"""POST /api/reset — reset the in-memory cluster state to its baseline.

Delegates to reset_cluster_state MCP tool. The frontend's Reset button calls
this between demo runs to restore the simulated cluster to its broken baseline.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from backend.mcp.client import MCPSubprocessError, get_mcp_client

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post(
    "/reset",
    response_model=dict,
    summary="Reset cluster state to baseline",
    description=(
        "Calls reset_cluster_state MCP tool, which deepcopies the frozen "
        "baseline scenario into the mutable current_state."
    ),
)
async def reset_cluster_state() -> dict:
    """Reset the MCP server's in-memory cluster state to the scenario baseline."""
    client = get_mcp_client()

    try:
        result = await client.call_tool("reset_cluster_state", {})
        logger.info("reset_cluster_state: MCP reset succeeded. result=%r", result)
    except MCPSubprocessError as exc:
        logger.error("reset_cluster_state: MCP error: %s", exc)
        raise HTTPException(
            status_code=503,
            detail=f"MCP server error during reset: {exc.detail}",
        ) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("reset_cluster_state: unexpected error: %s", exc)
        raise HTTPException(
            status_code=500,
            detail=f"Unexpected error during cluster reset: {exc}",
        ) from exc

    return {"status": "ok"}
