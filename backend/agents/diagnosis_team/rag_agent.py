"""RAG Agent node — Pinecone knowledge-base retrieval specialist.

Uses the ``create_react_agent`` prebuilt from LangGraph.  The agent owns the
Pinecone query strategy entirely: it queries, evaluates chunk relevance,
reformulates if results are weak, and terminates when confidence is high
enough or the iteration cap is reached.

After the agent run completes, the node parses the agent's final message for:
  - ``rag_results``    : List[dict] of retrieved chunks with metadata.
  - ``rag_confidence`` : float 0.0–1.0 overall confidence score.

SSE events emitted: AGENT_START, TOOL_CALL + TOOL_RESULT (per pinecone_query
call, extracted from the message history), AGENT_COMPLETE.

Max iterations: 5 (enforced via ``recursion_limit=10`` — each tool call
consumes two transitions: one for the LLM decision and one for tool execution).

Allowed imports: prompts/, models/, tools/, config/
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from backend.llm import get_llm_for_agent
from langgraph.prebuilt import create_react_agent


from backend.models.event import EventType, StatusEvent
from backend.models.state import DiagnosisSubgraphState
from backend.prompts.rag_agent import RAG_AGENT_PROMPT
from backend.tools.pinecone_tool import PineconeTool

logger = logging.getLogger(__name__)

# Constants

_AGENT_NAME = "rag_agent"
_TEAM = "troubleshoot"
_MAX_ITERATIONS = 5
# Each ReAct cycle = 1 LLM node + 1 tool node = 2 graph steps; add 1 buffer
_RECURSION_LIMIT = _MAX_ITERATIONS * 2 + 1

_CONFIDENCE_RE = re.compile(r"Overall confidence:\s*([\d.]+)", re.IGNORECASE)
_CHUNK_BLOCK_RE = re.compile(
    r"\[score=([\d.]+),\s*source=([^,\]]+),\s*section=([^\]]+)\]\s*\n(.*?)(?=\n\s*\[|\Z)",
    re.DOTALL,
)


# Helpers


def build_context(state: DiagnosisSubgraphState) -> str:
    """Build a concise cluster snapshot summary for the RAG Agent's prompt.

    Extracts the ``_findings_summary`` from the cluster snapshot so the RAG
    Agent understands the cluster context when deciding what to query.

    Args:
        state: Current diagnosis subgraph state.

    Returns:
        Summary string (max 2 000 characters) or a placeholder.
    """
    snapshot = state.get("cluster_snapshot") or {}
    summary = snapshot.get("_findings_summary", "No cluster findings available.")
    return summary[:2000]


def _make_event(
    event_type: EventType,
    message: str,
    payload: dict[str, Any] | None = None,
) -> StatusEvent:
    """Construct a StatusEvent for the RAG Agent.

    Args:
        event_type: The event category.
        message: Human-readable summary shown in the UI timeline.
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


def _get_llm() -> ChatGroq:
    """Instantiate the Gemini 2.0 Flash LLM for the RAG Agent.

    Returns:
        Configured ``ChatGroq`` instance.
    """
    return get_llm_for_agent("rag_agent")


def _parse_rag_output(
    text: str,
) -> tuple[list[dict[str, Any]], float]:
    """Parse rag_results and rag_confidence from the agent's final message.

    Looks for the ``RETRIEVAL COMPLETE`` section produced by the RAG Agent
    prompt and extracts chunk entries and the overall confidence score.

    Args:
        text: Content of the final AI message from the agent run.

    Returns:
        Tuple of (rag_results, rag_confidence).  rag_results is a list of
        dicts with keys: score, source, section, content.  rag_confidence
        defaults to 0.0 when parsing fails.
    """
    if not text:
        return [], 0.0

    # Extract confidence score
    conf_match = _CONFIDENCE_RE.search(text)
    rag_confidence = float(conf_match.group(1)) if conf_match else 0.0
    rag_confidence = max(0.0, min(1.0, rag_confidence))

    # Extract chunk blocks
    rag_results: list[dict[str, Any]] = []
    for match in _CHUNK_BLOCK_RE.finditer(text):
        try:
            rag_results.append({
                "score": float(match.group(1)),
                "source": match.group(2).strip(),
                "section": match.group(3).strip(),
                "content": match.group(4).strip(),
            })
        except (ValueError, IndexError):
            continue

    # Fallback: if no structured blocks found, wrap the whole text
    if not rag_results and text:
        rag_results = [{"score": rag_confidence, "source": "unknown", "section": "full_response", "content": text}]

    return rag_results, rag_confidence


def _extract_tool_events(messages: list[BaseMessage]) -> list[StatusEvent]:
    """Build TOOL_CALL and TOOL_RESULT events from the message history.

    Iterates the message list from the completed agent run and creates a
    StatusEvent for each tool invocation and its corresponding result.

    Args:
        messages: Full list of messages returned by the agent run.

    Returns:
        List of ``StatusEvent`` objects for tool calls and results.
    """
    tool_events: list[StatusEvent] = []
    for msg in messages:
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            for tc in msg.tool_calls:
                query = tc.get("args", {}).get("query", "")
                tool_events.append(_make_event(
                    EventType.TOOL_CALL,
                    f"pinecone_query: {query[:120]}",
                    {"tool": tc.get("name", "pinecone_query"), "params": tc.get("args", {})},
                ))
        elif isinstance(msg, ToolMessage):
            content_preview = (msg.content or "")[:300]
            tool_events.append(_make_event(
                EventType.TOOL_RESULT,
                "Pinecone results received",
                {"tool": "pinecone_query", "content_preview": content_preview},
            ))
    return tool_events


# Node function


async def rag_agent_node(state: DiagnosisSubgraphState) -> dict:
    """Execute the RAG Agent's Pinecone retrieval loop.

    Creates a ``create_react_agent`` with ``PineconeTool``, formats the
    initial human message from the research strategy and cluster context, and
    invokes the agent.  Parses the final message for structured results.

    Args:
        state: Current diagnosis subgraph state.  Must contain
            ``diagnosis_strategy`` (populated by the plan node) and
            ``cluster_snapshot``.

    Returns:
        Partial state update with ``rag_results``, ``rag_confidence``,
        and accumulated ``events``.
    """
    events: list[StatusEvent] = list(state.get("events") or [])
    events.append(_make_event(EventType.AGENT_START, "RAG Agent: querying knowledge base"))

    strategy = state.get("diagnosis_strategy")
    rag_queries_str = (
        "\n".join(f"  {i + 1}. {q}" for i, q in enumerate(strategy.rag_queries))
        if strategy and strategy.rag_queries
        else "  1. " + state["symptoms"]
    )
    cluster_summary = build_context(state)

    # Build system and human messages
    # Extract the formatted system message (no template variables in system part)
    system_msg = RAG_AGENT_PROMPT.messages[0].format()  # SystemMessagePromptTemplate → SystemMessage

    # Format the human message template with state values
    human_msg = RAG_AGENT_PROMPT.messages[1].format(
        symptoms=state["symptoms"],
        rag_queries=rag_queries_str,
        cluster_snapshot_summary=cluster_summary,
    )

    # Create and invoke the ReAct agent
    llm = _get_llm()
    tool = PineconeTool()
    agent = create_react_agent(llm, [tool])

    result = await agent.ainvoke(
        {"messages": [system_msg, human_msg]},
        config={"recursion_limit": _RECURSION_LIMIT},
    )

    # Collect tool events from message history
    all_messages: list[BaseMessage] = result.get("messages", [])
    events.extend(_extract_tool_events(all_messages))

    # Parse final AI message
    final_ai_text = ""
    for msg in reversed(all_messages):
        if isinstance(msg, AIMessage) and not getattr(msg, "tool_calls", None):
            final_ai_text = msg.content or ""
            break

    rag_results, rag_confidence = _parse_rag_output(final_ai_text)

    events.append(_make_event(
        EventType.AGENT_COMPLETE,
        f"RAG Agent complete. Confidence: {rag_confidence:.2f}, chunks: {len(rag_results)}",
        {"rag_confidence": rag_confidence, "chunk_count": len(rag_results)},
    ))

    logger.info(
        "RAG Agent completed: %d chunks, confidence=%.2f.",
        len(rag_results),
        rag_confidence,
    )

    return {
        "rag_results": rag_results,
        "rag_confidence": rag_confidence,
        "events": events,
    }
