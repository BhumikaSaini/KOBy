"""Cluster Inspector — manual ReAct agent node.

Implements the Cluster Inspector as a hand-rolled ReAct loop rather than
using the ``create_react_agent`` prebuilt.  This demonstrates a first-principles
understanding of the Thought → Action → Observation cycle.

The agent:
  1. Receives symptoms and (optional) retry context.
  2. Iterates: reason about which resource to inspect → call MCP read tool
     → observe the result → decide whether to continue.
  3. Terminates when it produces a FINDINGS SUMMARY or after 6 iterations.
  4. Returns ``cluster_snapshot`` (dict of all tool results) and the findings
     summary (stored under ``cluster_snapshot["_findings_summary"]``) into
     ``DiagnosisSubgraphState``.

SSE events emitted: AGENT_START, AGENT_THINKING (per iteration),
TOOL_CALL + TOOL_RESULT (per MCP call), AGENT_COMPLETE.

Design note — findings_summary storage:
  ``DiagnosisSubgraphState`` does not have a dedicated ``findings_summary``
  field.  The summary is stored inside ``cluster_snapshot`` under the
  ``"_findings_summary"`` key so downstream nodes can access it without
  a TypedDict modification.

Allowed imports: prompts/, models/, mcp/client, config/
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from backend.llm import get_llm_for_agent


from backend.mcp.client import MCPSubprocessError, get_mcp_client
from backend.models.event import EventType, StatusEvent
from backend.models.state import DiagnosisSubgraphState
from backend.prompts.cluster_inspector import CLUSTER_INSPECTOR_REACT_PROMPT

logger = logging.getLogger(__name__)

# Constants

_AGENT_NAME = "cluster_inspector"
_TEAM = "troubleshoot"
_MAX_ITERATIONS = 6

# Regex patterns for parsing ReAct output
_ACTION_RE = re.compile(r"Action:\s*(.+?)(?:\n|$)", re.IGNORECASE)
_ACTION_INPUT_RE = re.compile(r"Action Input:\s*(\{.*?\})", re.IGNORECASE | re.DOTALL)
_FINDINGS_MARKER = "FINDINGS SUMMARY"


# Helpers


def build_context(state: DiagnosisSubgraphState) -> str:
    """Build a human-readable context string for the Cluster Inspector.

    Summarises the session and any retry gaps so they can be included in
    the formatted prompt message.

    Args:
        state: Current diagnosis subgraph state.

    Returns:
        Multi-line context string, empty string when there is no context.
    """
    parts: list[str] = [f"Session: {state.get('session_id', 'unknown')}"]
    retry_context = state.get("retry_context") or []
    if retry_context:
        parts.append("Gaps from previous diagnosis attempt:")
        for gap in retry_context:
            parts.append(f"  • {gap}")
    return "\n".join(parts)


def _make_event(
    event_type: EventType,
    message: str,
    payload: dict[str, Any] | None = None,
) -> StatusEvent:
    """Construct a StatusEvent for the Cluster Inspector.

    Args:
        event_type: The event category.
        message: Human-readable summary shown in the UI timeline.
        payload: Optional structured data attached to the event.

    Returns:
        A populated ``StatusEvent`` instance.
    """
    return StatusEvent(
        type=event_type,
        agent_name=_AGENT_NAME,
        team=_TEAM,
        message=message,
        payload=payload,
        timestamp=datetime.now(tz=timezone.utc),
    )


def _get_llm() -> ChatGroq:
    """Instantiate the Gemini 2.0 Flash LLM for this agent.

    Reads the API key from application settings.  Temperature is set low
    (0.1) to keep the ReAct reasoning deterministic and grounded.

    Returns:
        Configured ``ChatGroq`` instance.
    """
    return get_llm_for_agent("cluster_inspector")


def _parse_action(text: str) -> tuple[str | None, dict[str, Any]]:
    """Extract tool name and parameters from a ReAct-formatted LLM response.

    Searches for ``Action: <tool_name>`` and ``Action Input: <json>`` lines
    in the LLM output text.

    Args:
        text: Raw LLM response string from one ReAct iteration.

    Returns:
        Tuple of (tool_name, params_dict).  tool_name is ``None`` when no
        Action line is found.  params_dict is ``{}`` when parsing fails.
    """
    action_match = _ACTION_RE.search(text)
    if not action_match:
        return None, {}

    tool_name = action_match.group(1).strip()

    input_match = _ACTION_INPUT_RE.search(text)
    if not input_match:
        return tool_name, {}

    try:
        params = json.loads(input_match.group(1))
        return tool_name, params if isinstance(params, dict) else {}
    except json.JSONDecodeError:
        logger.warning("Cluster Inspector: could not parse Action Input JSON.")
        return tool_name, {}


# Node function


async def cluster_inspector_node(state: DiagnosisSubgraphState) -> dict:
    """Execute the Cluster Inspector's manual ReAct loop.

    Iterates up to ``_MAX_ITERATIONS`` Thought/Action/Observation cycles,
    calling MCP read tools to assemble evidence.  On finding a FINDINGS
    SUMMARY section in the LLM output (or on hitting the iteration cap),
    terminates and returns the collected snapshot.

    Args:
        state: Current diagnosis subgraph state containing ``symptoms`` and
            optional ``retry_context``.

    Returns:
        Partial state update dict with ``cluster_snapshot`` and ``events``.
        The findings summary text is stored inside
        ``cluster_snapshot["_findings_summary"]``.
    """
    events: list[StatusEvent] = list(state.get("events") or [])
    cluster_snapshot: dict[str, Any] = {}

    events.append(_make_event(EventType.AGENT_START, "Cluster Inspector: gathering cluster evidence"))

    llm = _get_llm()
    retry_ctx_str = "\n".join(state.get("retry_context") or []) or "None"

    # Build initial conversation from prompt template
    formatted_msgs = CLUSTER_INSPECTOR_REACT_PROMPT.format_messages(
        symptoms=state["symptoms"],
        retry_context=retry_ctx_str,
    )
    messages = list(formatted_msgs)
    findings_summary = ""

    for iteration in range(_MAX_ITERATIONS):
        logger.debug("Cluster Inspector: iteration %d/%d", iteration + 1, _MAX_ITERATIONS)

        # LLM reasoning call
        response = await llm.ainvoke(messages)
        text: str = response.content or ""

        # Emit thinking event (truncated to avoid huge payloads)
        events.append(_make_event(
            EventType.AGENT_THINKING,
            text[:600],
            {"iteration": iteration + 1},
        ))

        messages.append(AIMessage(content=text))

        # Check for terminal findings summary
        if _FINDINGS_MARKER in text.upper():
            idx = text.upper().index(_FINDINGS_MARKER)
            findings_summary = text[idx:]
            logger.debug("Cluster Inspector: findings summary detected on iteration %d.", iteration + 1)
            break

        # Parse Action / Action Input
        tool_name, params = _parse_action(text)
        if not tool_name:
            # LLM did not produce an action — treat remaining text as summary
            findings_summary = text
            logger.debug("Cluster Inspector: no action found; treating as summary.")
            break

        # Emit TOOL_CALL event
        events.append(_make_event(
            EventType.TOOL_CALL,
            f"Calling MCP tool: {tool_name}",
            {"tool": tool_name, "params": params},
        ))

        # Execute MCP tool
        try:
            result = await get_mcp_client().call_tool(tool_name, params)
        except MCPSubprocessError as exc:
            logger.warning("Cluster Inspector: MCP call failed: %s", exc)
            result = {"error": True, "message": str(exc), "tool": tool_name}

        # Store raw result in snapshot under a unique key
        snapshot_key = f"{tool_name}_{iteration}"
        cluster_snapshot[snapshot_key] = result

        # Emit TOOL_RESULT event
        result_preview = json.dumps(result)[:500]
        events.append(_make_event(
            EventType.TOOL_RESULT,
            f"{tool_name} result received",
            {"tool": tool_name, "result_preview": result_preview},
        ))

        # Add observation to conversation
        observation_text = f"Observation: {json.dumps(result, indent=2)}"
        messages.append(HumanMessage(content=observation_text))

    # If we ran out of iterations without a summary, use last LLM response
    if not findings_summary and messages:
        last_ai = next(
            (m.content for m in reversed(messages) if isinstance(m, AIMessage)),
            "Investigation complete.",
        )
        findings_summary = last_ai

    # Store the findings summary inside the snapshot under a private key
    cluster_snapshot["_findings_summary"] = findings_summary

    events.append(_make_event(
        EventType.AGENT_COMPLETE,
        "Cluster Inspector: evidence collection complete",
        {
            "tools_called": len([k for k in cluster_snapshot if not k.startswith("_")]),
            "findings_length": len(findings_summary),
        },
    ))

    logger.info(
        "Cluster Inspector completed. Tools called: %d.",
        len([k for k in cluster_snapshot if not k.startswith("_")]),
    )

    return {
        "cluster_snapshot": cluster_snapshot,
        "events": events,
    }
