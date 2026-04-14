"""POST /api/resume — resume a LangGraph run after HITL approval/rejection.

Retrieves the compiled graph from SESSION_REGISTRY, injects the user's
decision via graph.update_state() (as_node="hitl_gate"), then re-invokes
the graph with input=None to resume from the last checkpoint.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend.api.registry import SESSION_REGISTRY
from backend.streaming.sse import stream_graph_events

logger = logging.getLogger(__name__)
router = APIRouter()


class ResumeRequest(BaseModel):
    """Body for POST /api/resume."""
    session_id: str
    decision: str  # "approved" | "edited" | "rejected"
    edits: dict[str, Any] | None = None


@router.post(
    "/resume",
    summary="Resume a KOBy run after HITL gate",
    description=(
        "Injects the HITL decision into the paused LangGraph checkpoint "
        "and resumes execution. Returns a new SSE stream continuing "
        "from the point of the interrupt."
    ),
)
async def resume_agent(request: ResumeRequest) -> StreamingResponse:
    """Resume a HITL-interrupted LangGraph run."""
    session_id: str = request.session_id

    entry: dict[str, Any] | None = SESSION_REGISTRY.get(session_id)
    if entry is None:
        logger.warning("resume_agent: session_id=%r not found in SESSION_REGISTRY.", session_id)
        raise HTTPException(
            status_code=404,
            detail=(
                f"No active session found for session_id={session_id!r}. "
                "Either the session has not been started or the server was restarted."
            ),
        )

    graph: Any = entry["graph"]
    config: dict[str, Any] = entry["config"]

    # Inject the HITL decision so the conditional edge routing fires on resume.
    state_update: dict[str, Any] = {
        "hitl_decision": request.decision,
        "user_edits": request.edits,
    }

    try:
        await graph.aupdate_state(config, state_update, as_node="hitl_gate")
        logger.info(
            "resume_agent: session=%s decision=%r update_state succeeded.",
            session_id, request.decision,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("resume_agent: update_state failed for session=%s: %s", session_id, exc)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to inject HITL decision into graph state: {exc}",
        ) from exc

    # input=None resumes from the last checkpoint rather than starting fresh.
    return StreamingResponse(
        stream_graph_events(graph, None, config),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
