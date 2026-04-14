"""HITL gate node — human-in-the-loop approval checkpoint.

This module implements the ``hitl_gate`` LangGraph node.  It suspends graph
execution at the HITL checkpoint using ``langgraph.types.interrupt()`` so
that a human operator can review the proposed PatchPlan before any write
tools are executed.

Execution flow::

    1. First pass (graph running normally):
       - Emit AGENT_START event.
       - Call interrupt(patch_plan_payload) — graph suspends here.
       - The interrupt payload is accessible to the SSE streaming layer,
         which converts it to a HITL_REQUIRED SSE event sent to the frontend.

    2. Resume (after POST /api/resume with decision + optional edits):
       - The caller writes {hitl_decision, user_edits} to the graph state
         via graph.update_state() before resuming.
       - interrupt() returns the resume value.
       - Emit AGENT_THINKING event with the operator's decision.
       - Emit AGENT_COMPLETE event.
       - Return the updated state (hitl_decision + user_edits).

Design note — HITL_REQUIRED SSE event:
    The ``hitl_gate`` node stores the PatchPlan payload in the interrupt
    value so the SSE streaming layer (step 10) can emit a HITL_REQUIRED
    event when it sees an ``on_chain_stream`` event containing the interrupt
    payload.  The node itself emits AGENT_START before the interrupt and
    AGENT_COMPLETE after resume — both will be flushed through the SSE
    stream correctly because state mutations from completed nodes are
    committed by LangGraph before the interrupt exception propagates.

Spec gap recorded in BUILD_TRACKER.md:
    The node cannot emit HITL_REQUIRED itself (state mutations of the
    interrupted node are not committed before the interrupt exception is
    raised in a subgraph context).  The SSE streaming layer handles this.

Allowed imports: prompts/, models/, mcp/client, config/
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from langgraph.types import interrupt

from backend.models.event import EventType, StatusEvent
from backend.models.state import PatchingSubgraphState

logger = logging.getLogger(__name__)

# Constants

_AGENT_NAME = "hitl_gate"
_TEAM = "patching"


# Helpers


def build_context(state: PatchingSubgraphState) -> dict[str, Any]:
    """Build context for the HITL gate node.

    Extracts the PatchPlan payload dict to include in the interrupt value,
    so the SSE streaming layer can surface it in the HITL_REQUIRED event.

    Args:
        state: Current patching subgraph state.  Must contain ``patch_plan``.

    Returns:
        Dict with ``patch_plan`` (as a dict) and ``session_id``.
    """
    plan = state.get("patch_plan")
    return {
        "patch_plan": plan.model_dump() if plan is not None else {},
        "session_id": state.get("session_id", ""),
    }


def _make_event(
    event_type: EventType,
    message: str,
    payload: dict[str, Any] | None = None,
) -> StatusEvent:
    """Construct a StatusEvent for the HITL gate.

    Args:
        event_type: The event category.
        message: Human-readable summary for the UI timeline.
        payload: Optional structured data.

    Returns:
        Populated ``StatusEvent``.
    """
    return StatusEvent(
        type=event_type,
        agent_name=_AGENT_NAME,
        team=_TEAM,
        message=message,
        payload=payload,
        timestamp=datetime.now(tz=timezone.utc),
    )


# Node function


async def hitl_gate_node(state: PatchingSubgraphState) -> dict:
    """Suspend graph execution for human review of the PatchPlan.

    On first pass:
      - Emits AGENT_START event indicating approval is required.
      - Calls ``interrupt()`` with the PatchPlan payload.  Execution suspends
        here until the caller resumes the graph via ``graph.update_state()``
        and a subsequent ``ainvoke`` / ``astream_events`` call.

    On resume:
      - ``interrupt()`` returns the value passed to ``graph.update_state()``.
      - Reads ``hitl_decision`` and ``user_edits`` from state (written by
        the API layer before resuming).
      - Emits AGENT_THINKING (decision received) and AGENT_COMPLETE.
      - Returns updated state so the conditional edge can route correctly.

    Args:
        state: Current patching subgraph state.  On first pass contains
            ``patch_plan``.  On resume contains ``hitl_decision`` and
            optionally ``user_edits`` (written by the API resume handler).

    Returns:
        Partial state update dict with ``hitl_decision``, ``user_edits``,
        and accumulated ``events``.
    """
    events: list[StatusEvent] = list(state.get("events") or [])

    plan = state.get("patch_plan")
    step_count = len(plan.steps) if plan is not None else 0

    events.append(
        _make_event(
            EventType.AGENT_START,
            f"HITL gate: awaiting human approval for {step_count}-step patch plan.",
            {
                "step_count": step_count,
                "patch_plan": plan.model_dump() if plan is not None else {},
            },
        )
    )

    # Build the interrupt payload — the SSE streaming layer will emit
    # a HITL_REQUIRED event when it sees this interrupt value.
    ctx = build_context(state)
    interrupt_payload: dict[str, Any] = {
        "type": "hitl_required",
        "patch_plan": ctx["patch_plan"],
        "session_id": ctx["session_id"],
    }

    # Suspend execution — resumes when graph.update_state() is called
    # The value returned by interrupt() is whatever was passed to
    # graph.update_state() as the resume value.  In our case the API handler
    # writes hitl_decision + user_edits to state directly, so we only
    # use interrupt() as a checkpoint signal — the resume value is ignored.
    _ = interrupt(interrupt_payload)

    # After resume
    hitl_decision: str = state.get("hitl_decision") or "rejected"
    user_edits: dict | None = state.get("user_edits")

    logger.info(
        "HITL gate resumed: decision=%s, has_edits=%s.",
        hitl_decision,
        user_edits is not None,
    )

    events.append(
        _make_event(
            EventType.AGENT_THINKING,
            f"Operator decision received: {hitl_decision}.",
            {
                "hitl_decision": hitl_decision,
                "has_edits": user_edits is not None,
                "edit_count": len(user_edits) if user_edits else 0,
            },
        )
    )
    events.append(
        _make_event(
            EventType.AGENT_COMPLETE,
            f"HITL gate: plan {hitl_decision}. Routing to next stage.",
            {"hitl_decision": hitl_decision},
        )
    )

    return {
        "hitl_decision": hitl_decision,
        "user_edits": user_edits,
        "events": events,
    }
