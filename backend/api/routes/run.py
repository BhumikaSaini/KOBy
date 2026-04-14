"""POST /api/run — start a new KOBy agent run and return an SSE stream.

Loads the named scenario into MCP memory, builds the Orchestrator graph,
stores the compiled graph in SESSION_REGISTRY, and returns a StreamingResponse
of astream_events translated to Server-Sent Events.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend.agents.orchestrator.graph import build_orchestrator_graph
from backend.api.registry import SESSION_REGISTRY
from backend.config.settings import get_settings
from backend.mcp.client import MCPSubprocessError, get_mcp_client
from backend.models.state import OrchestratorState
from backend.streaming.sse import stream_graph_events

logger = logging.getLogger(__name__)
router = APIRouter()


class RunRequest(BaseModel):
    """Body for POST /api/run."""
    session_id: str
    symptoms: str
    scenario: str
    initial_cluster_info: str | None = None


def _load_scenario_json(scenario: str) -> dict[str, Any]:
    settings = get_settings()
    path = os.path.join(settings.cluster_scenarios_path, f"{scenario}.json")

    if not os.path.exists(path):
        raise HTTPException(
            status_code=404,
            detail=f"Scenario {scenario!r} not found at {path}.",
        )

    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Scenario file {scenario!r} is not valid JSON: {exc}",
        ) from exc


async def _reset_mcp_to_scenario(scenario: str) -> None:
    client = get_mcp_client()
    try:
        await client.call_tool("reset_cluster_state", {"scenario": scenario})
        logger.info("_reset_mcp_to_scenario: MCP loaded scenario %r.", scenario)
    except MCPSubprocessError as exc:
        logger.error("_reset_mcp_to_scenario: MCP error loading scenario %r: %s", scenario, exc)
        raise HTTPException(
            status_code=503,
            detail=f"MCP server error loading scenario {scenario!r}: {exc.detail}",
        ) from exc


@router.post(
    "/run",
    summary="Start a KOBy agent run",
    description=(
        "Loads the named cluster scenario into MCP memory, builds the "
        "Orchestrator graph, stores the compiled graph in the session "
        "registry, and returns an SSE stream of StatusEvent objects."
    ),
)
async def run_agent(request: RunRequest) -> StreamingResponse:
    """Start a new agent run and stream events as Server-Sent Events."""
    session_id: str = request.session_id
    scenario: str = request.scenario

    scenario_data: dict[str, Any] = _load_scenario_json(scenario)
    await _reset_mcp_to_scenario(scenario)

    initial_cluster_info: str = request.initial_cluster_info or json.dumps(
        scenario_data, indent=2
    )

    graph = build_orchestrator_graph()
    config: dict[str, Any] = {"configurable": {"thread_id": session_id}}

    SESSION_REGISTRY[session_id] = {"graph": graph, "config": config}
    logger.info(
        "run_agent: session=%s scenario=%r registered in SESSION_REGISTRY.",
        session_id, scenario,
    )

    initial_state: OrchestratorState = {  # type: ignore[typeddict-item]
        "session_id": session_id,
        "symptoms": request.symptoms,
        "initial_cluster_info": initial_cluster_info,
        "todo_file_path": "",
        "todo_items": [],
        "diagnosis_result": None,
        "patch_plan": None,
        "validation_result": None,
        "diagnosis_retries": 0,
        "current_phase": "diagnosing",
        "failure_reason": None,
        "events": [],
    }

    return StreamingResponse(
        stream_graph_events(graph, initial_state, config),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
