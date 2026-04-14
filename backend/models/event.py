"""SSE event models: EventType enum and StatusEvent payload.

Every agent and supervisor emits StatusEvent objects into the unified SSE
stream.  The streaming layer serialises them to JSON and forwards them to
the frontend via Server-Sent Events.

EventType values are mirrored on the frontend in constants/events.ts.

Allowed imports: nothing from this project (models/ must stay a leaf).
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class EventType(str, Enum):
    """All SSE event types emitted by the agent system.

    Using (str, Enum) ensures JSON serialisation produces the string value
    rather than the enum member name, which keeps the SSE stream and the
    frontend constants in sync without extra serialisation logic.

    Values:
        AGENT_START:    An agent has begun executing.
        AGENT_THINKING: A streaming LLM token chunk from a supervisor.
            Tokens are appended by the frontend — not treated as new events.
        TOOL_CALL:      An agent is about to invoke a tool (MCP or LangChain).
        TOOL_RESULT:    A tool returned a result to an agent.
        AGENT_COMPLETE: An agent has finished and produced its output.
        HITL_REQUIRED:  The HITL gate has fired; execution is suspended.
            The payload carries the serialised PatchPlan for the UI.
        ERROR:          An unrecoverable error occurred.
            Always visible in the UI — never collapsed.
        RESET_COMPLETE: The cluster state has been reset to baseline.
    """

    AGENT_START = "agent_start"
    AGENT_THINKING = "agent_thinking"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    AGENT_COMPLETE = "agent_complete"
    HITL_REQUIRED = "hitl_required"
    ERROR = "error"
    RESET_COMPLETE = "reset_complete"


class StatusEvent(BaseModel):
    """A single SSE event emitted by an agent or supervisor.

    The streaming layer (backend/streaming/sse.py) maps LangGraph
    astream_events output to StatusEvent objects and yields them as
    newline-delimited JSON strings in the SSE response.

    The frontend accumulates events in agentStore and groups them by
    agent_name for the timeline rendering.

    Attributes:
        type: The category of event; drives frontend rendering logic.
        agent_name: Canonical name of the emitting agent, e.g.
            "cluster_inspector" or "patch_supervisor".
        team: High-level team the agent belongs to.
            One of "orchestrator", "troubleshoot", or "patching".
        message: Human-readable summary of the event, shown in the timeline.
        payload: Optional structured data attached to the event.
            HITL_REQUIRED events carry the serialised PatchPlan here.
            TOOL_CALL / TOOL_RESULT events carry tool name and args/result.
        timestamp: UTC timestamp when the event was created.
            Auto-populated to the current UTC time if not supplied.
    """

    type: EventType
    agent_name: str
    team: str = Field(
        description='One of "orchestrator", "troubleshoot", or "patching".'
    )
    message: str
    payload: dict[str, Any] | None = None
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(tz=timezone.utc)
    )
