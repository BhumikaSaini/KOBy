"""Node metadata tables and helper functions for the SSE streaming layer.

This private module is imported exclusively by ``backend.streaming.sse``.
It collects all static configuration (node sets, team mappings, agent-name
aliases) and the small helper functions that transform raw LangGraph event
dicts into ``StatusEvent`` fields.

Keeping this data separate from the generator function lets ``sse.py`` stay
well under the 500-line modularization limit.

Allowed imports: models/ only.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from backend.models.event import EventType, StatusEvent

# Node classification sets

# Nodes that produce AGENT_START + AGENT_COMPLETE events.
# Subgraph container nodes ("diagnosis_subgraph", "patching_subgraph") are
# intentionally excluded — they are internal routing wrappers without their
# own timeline representation.
TRACKED_NODES: frozenset[str] = frozenset(
    {
        # Orchestrator non-LLM nodes
        "receive_trigger",
        "create_todo",
        "check_diagnosis_quality",
        "prepare_retry_context",
        "cannot_diagnose",
        "update_todo_and_summarize",
        # Diagnosis team
        "cluster_inspector",
        "diagnosis_supervisor_plan",
        "rag_agent",
        "check_rag_confidence",
        "web_search_agent",
        "diagnosis_supervisor_synthesize",
        "self_validate_diagnosis",
        # Patching team
        "patch_supervisor_plan",
        "hitl_gate",
        "patch_supervisor_revise",
        "patch_executor",
        "patch_validator",
        "patch_supervisor_evaluate",
    }
)

# Nodes whose LLM token stream produces AGENT_THINKING events.
# Only supervisor / quality-gate nodes — tool-calling ReAct agents emit
# TOOL_CALL / TOOL_RESULT events instead.
THINKING_NODES: frozenset[str] = frozenset(
    {
        # Orchestrator supervisors
        "check_diagnosis_quality",
        "update_todo_and_summarize",
        # Diagnosis supervisors
        "diagnosis_supervisor_plan",
        "diagnosis_supervisor_synthesize",
        "self_validate_diagnosis",
        # Patching supervisors
        "patch_supervisor_plan",
        "patch_supervisor_revise",
        "patch_supervisor_evaluate",
    }
)

# Agent name aliases

# Nodes whose ``agent_name`` in ``StatusEvent`` differs from the node name.
# Nodes that share a logical agent are normalised to a single display name so
# the frontend groups their events under one agent card.
_NODE_AGENT: dict[str, str] = {
    "diagnosis_supervisor_plan": "diagnosis_supervisor",
    "diagnosis_supervisor_synthesize": "diagnosis_supervisor",
    "patch_supervisor_plan": "patch_supervisor",
    "patch_supervisor_revise": "patch_supervisor",
    "patch_supervisor_evaluate": "patch_supervisor",
}

# Team mapping

# Maps every node name → team string for frontend colour-coding.
_NODE_TEAM: dict[str, str] = {
    # Orchestrator
    "receive_trigger": "orchestrator",
    "create_todo": "orchestrator",
    "diagnosis_subgraph": "orchestrator",
    "check_diagnosis_quality": "orchestrator",
    "prepare_retry_context": "orchestrator",
    "cannot_diagnose": "orchestrator",
    "patching_subgraph": "orchestrator",
    "update_todo_and_summarize": "orchestrator",
    # Diagnosis team
    "cluster_inspector": "troubleshoot",
    "diagnosis_supervisor_plan": "troubleshoot",
    "diagnosis_supervisor_synthesize": "troubleshoot",
    "rag_agent": "troubleshoot",
    "check_rag_confidence": "troubleshoot",
    "web_search_agent": "troubleshoot",
    "self_validate_diagnosis": "troubleshoot",
    # Patching team
    "patch_supervisor_plan": "patching",
    "hitl_gate": "patching",
    "patch_supervisor_revise": "patching",
    "patch_executor": "patching",
    "patch_validator": "patching",
    "patch_supervisor_evaluate": "patching",
}

_DEFAULT_TEAM = "orchestrator"

# Public helper functions


def resolve_agent_name(node: str) -> str:
    """Return the canonical display agent name for a LangGraph node.

    Args:
        node: Raw LangGraph node name.

    Returns:
        Canonical agent name string for the frontend timeline.
    """
    return _NODE_AGENT.get(node, node)


def resolve_team(node: str) -> str:
    """Return the team string for a LangGraph node.

    Args:
        node: Raw LangGraph node name.

    Returns:
        One of ``"orchestrator"``, ``"troubleshoot"``, or ``"patching"``.
    """
    return _NODE_TEAM.get(node, _DEFAULT_TEAM)


def node_from_event(event: dict[str, Any]) -> str:
    """Extract the executing LangGraph node name from an event dict.

    For ``on_chain_*`` events the node name is in ``event["name"]``.
    For ``on_chat_model_stream`` and ``on_tool_*`` events the node is stored
    in ``event["metadata"]["langgraph_node"]``.  Falls back to
    ``event["name"]`` if the metadata key is absent.

    Args:
        event: A raw LangGraph ``astream_events`` dict.

    Returns:
        Node name string, or empty string if not determinable.
    """
    metadata: dict[str, Any] = event.get("metadata") or {}
    return metadata.get("langgraph_node") or event.get("name") or ""


def extract_token(event: dict[str, Any]) -> str:
    """Extract a text token from an ``on_chat_model_stream`` event.

    LangGraph places the model chunk in ``event["data"]["chunk"]``.  The
    chunk is a ``BaseMessageChunk``-compatible object whose ``content``
    attribute may be a plain string or a list of content blocks.

    Args:
        event: A raw ``on_chat_model_stream`` LangGraph event.

    Returns:
        Extracted text string, or ``""`` if no text content is present.
    """
    chunk = (event.get("data") or {}).get("chunk")
    if chunk is None:
        return ""

    content = getattr(chunk, "content", None)
    if content is None:
        return ""

    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and "text" in block:
                parts.append(str(block["text"]))
        return "".join(parts)

    return str(content)


def make_event(
    event_type: EventType,
    node: str,
    message: str,
    payload: dict[str, Any] | None = None,
) -> StatusEvent:
    """Construct a ``StatusEvent`` for a given LangGraph node.

    Resolves the canonical agent name and team from the node name.

    Args:
        event_type: The event category (``EventType`` enum member).
        node: Raw LangGraph node name used to resolve agent name and team.
        message: Human-readable message for the frontend timeline.
        payload: Optional structured payload.

    Returns:
        Populated ``StatusEvent`` with a UTC timestamp.
    """
    return StatusEvent(
        type=event_type,
        agent_name=resolve_agent_name(node),
        team=resolve_team(node),
        message=message,
        payload=payload,
        timestamp=datetime.now(tz=timezone.utc),
    )


def extract_interrupt_payload(value: Any) -> dict[str, Any] | None:
    """Extract the HITL interrupt payload dict from a raw interrupt value.

    Handles the following wrapping patterns produced by different LangGraph
    versions:
    - Raw dict: ``{"type": "hitl_required", ...}``
    - Tuple/list wrapper: ``({"type": "hitl_required", ...},)``
    - Interrupt object with ``.value`` attribute containing one of the above.

    Args:
        value: Raw interrupt value from the LangGraph event stream or
            ``GraphInterrupt`` exception.

    Returns:
        The interrupt payload dict if it contains ``type == "hitl_required"``,
        otherwise ``None``.
    """
    # Unwrap LangGraph Interrupt objects (langgraph.types.Interrupt in ≥0.2).
    inner: Any = getattr(value, "value", value)

    # Unwrap tuple/list containers.
    if isinstance(inner, (tuple, list)) and len(inner) > 0:
        inner = inner[0]
        # One more level of unwrap for nested Interrupt objects.
        inner = getattr(inner, "value", inner)

    if not isinstance(inner, dict):
        return None

    if inner.get("type") == "hitl_required":
        return inner

    return None


def normalise_tool_args(raw_input: Any) -> dict[str, Any]:
    """Normalise a tool's input value to a JSON-serialisable dict.

    Args:
        raw_input: Raw ``input`` value from an ``on_tool_start`` event.

    Returns:
        A plain dict suitable for inclusion in a ``StatusEvent`` payload.
    """
    if isinstance(raw_input, dict):
        return raw_input
    if isinstance(raw_input, str):
        return {"query": raw_input}
    return {"input": str(raw_input) if raw_input is not None else ""}


def normalise_tool_result(tool_name: str, raw_output: Any) -> dict[str, Any]:
    """Normalise a tool's output value to a JSON-serialisable dict.

    Args:
        tool_name: Name of the tool that returned the result.
        raw_output: Raw ``output`` value from an ``on_tool_end`` event.

    Returns:
        A plain dict with ``tool_name`` and ``result`` keys.
    """
    if hasattr(raw_output, "content"):
        # LangChain ToolMessage or BaseMessage
        return {"tool_name": tool_name, "result": raw_output.content}
    if isinstance(raw_output, (dict, str)):
        return {"tool_name": tool_name, "result": raw_output}
    return {
        "tool_name": tool_name,
        "result": str(raw_output) if raw_output is not None else "",
    }
