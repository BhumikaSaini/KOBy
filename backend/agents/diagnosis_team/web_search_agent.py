"""Web Search Agent node — Tavily web search specialist.

Uses the ``create_react_agent`` prebuilt from LangGraph.  Invoked only when
the RAG Agent's confidence falls below the strategy threshold.  The agent
owns the Tavily query strategy: it searches, evaluates actionability of
results, reformulates if needed, and terminates when coverage is sufficient
or the iteration cap is reached.

After the agent run, the node parses the final message for:
  - ``web_search_results``: List[dict] with title, url, content, and
    actionability score per result.

SSE events emitted: AGENT_START, TOOL_CALL + TOOL_RESULT (per tavily_search
call, extracted from message history), AGENT_COMPLETE.

Max iterations: 5 (enforced via ``recursion_limit=11``).

Allowed imports: prompts/, models/, tools/, config/
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from backend.llm import get_llm_for_agent
from langgraph.prebuilt import create_react_agent


from backend.models.event import EventType, StatusEvent
from backend.models.state import DiagnosisSubgraphState
from backend.prompts.web_search_agent import WEB_SEARCH_AGENT_PROMPT
from backend.tools.tavily_tool import TavilyTool

logger = logging.getLogger(__name__)

# Constants

_AGENT_NAME = "web_search_agent"
_TEAM = "troubleshoot"
_MAX_ITERATIONS = 5
_RECURSION_LIMIT = _MAX_ITERATIONS * 2 + 1

# Parses result blocks from WEB SEARCH COMPLETE section:
# "1. [actionability=0.85]\n   Title: ...\n   URL: ...\n   Summary: ..."
_RESULT_BLOCK_RE = re.compile(
    r"\d+\.\s*\[actionability=([\d.]+)\]\s*\n"
    r"\s*Title:\s*(.+?)\n"
    r"\s*URL:\s*(https?://\S+)\s*\n"
    r"\s*Summary:\s*(.*?)(?=\n\s*\d+\.\s*\[|\Z)",
    re.DOTALL | re.IGNORECASE,
)


# Helpers


def build_context(state: DiagnosisSubgraphState) -> str:
    """Build a concise cluster snapshot summary for the Web Search Agent.

    Provides the agent with enough context to formulate targeted queries.

    Args:
        state: Current diagnosis subgraph state.

    Returns:
        Summary string (max 1 000 characters) or a placeholder.
    """
    snapshot = state.get("cluster_snapshot") or {}
    summary = snapshot.get("_findings_summary", "No cluster findings available.")
    return summary[:1000]


def _make_event(
    event_type: EventType,
    message: str,
    payload: dict[str, Any] | None = None,
) -> StatusEvent:
    """Construct a StatusEvent for the Web Search Agent.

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
    """Instantiate the Gemini 2.0 Flash LLM for the Web Search Agent.

    Returns:
        Configured ``ChatGroq`` instance.
    """
    return get_llm_for_agent("web_search_agent")


def _parse_web_search_output(text: str) -> list[dict[str, Any]]:
    """Parse web_search_results from the agent's final message.

    Looks for the ``WEB SEARCH COMPLETE`` section and extracts individual
    result entries with title, URL, summary, and actionability score.

    Args:
        text: Content of the final AI message from the agent run.

    Returns:
        List of result dicts.  Each dict has: title, url, content,
        actionability_score.  Returns a single fallback entry when
        structured parsing fails.
    """
    if not text:
        return []

    results: list[dict[str, Any]] = []
    for match in _RESULT_BLOCK_RE.finditer(text):
        try:
            results.append({
                "title": match.group(2).strip(),
                "url": match.group(3).strip(),
                "content": match.group(4).strip(),
                "actionability_score": float(match.group(1)),
            })
        except (ValueError, IndexError):
            continue

    # Fallback: include the full text as a single unstructured result
    if not results and text:
        results = [{
            "title": "Web search results",
            "url": "",
            "content": text[:2000],
            "actionability_score": 0.5,
        }]

    return results


def _extract_tool_events(messages: list[BaseMessage]) -> list[StatusEvent]:
    """Build TOOL_CALL and TOOL_RESULT events from the agent message history.

    Args:
        messages: Full message list from the completed agent run.

    Returns:
        List of StatusEvent objects for each tool call / result pair.
    """
    tool_events: list[StatusEvent] = []
    for msg in messages:
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            for tc in msg.tool_calls:
                query = tc.get("args", {}).get("query", "")
                tool_events.append(_make_event(
                    EventType.TOOL_CALL,
                    f"tavily_search: {query[:120]}",
                    {"tool": tc.get("name", "tavily_search"), "params": tc.get("args", {})},
                ))
        elif isinstance(msg, ToolMessage):
            content_preview = (msg.content or "")[:300]
            tool_events.append(_make_event(
                EventType.TOOL_RESULT,
                "Web search results received",
                {"tool": "tavily_search", "content_preview": content_preview},
            ))
    return tool_events


# Node function


async def web_search_agent_node(state: DiagnosisSubgraphState) -> dict:
    """Execute the Web Search Agent's Tavily search loop.

    Creates a ``create_react_agent`` with ``TavilyTool``, formats the initial
    human message with the diagnosis context and RAG gap information, and
    invokes the agent.

    Args:
        state: Current diagnosis subgraph state.  Must contain
            ``diagnosis_strategy`` (for tavily_queries), ``rag_confidence``,
            and ``cluster_snapshot``.

    Returns:
        Partial state update with ``web_search_results`` and accumulated
        ``events``.
    """
    events: list[StatusEvent] = list(state.get("events") or [])
    events.append(_make_event(EventType.AGENT_START, "Web Search Agent: supplementing knowledge base"))

    strategy = state.get("diagnosis_strategy")
    rag_confidence = state.get("rag_confidence") or 0.0
    threshold = strategy.confidence_threshold if strategy else 0.7

    tavily_queries_str = (
        "\n".join(f"  {i + 1}. {q}" for i, q in enumerate(strategy.tavily_queries))
        if strategy and strategy.tavily_queries
        else "  1. " + state["symptoms"]
    )

    # Derive RAG gaps from rag_results (low-score or missing coverage areas)
    rag_results = state.get("rag_results") or []
    rag_gaps_str = (
        "RAG returned no high-confidence chunks covering causes or resolution steps."
        if not rag_results
        else f"RAG confidence {rag_confidence:.2f} (below threshold {threshold:.2f}); coverage gaps in retrieved chunks."
    )

    cluster_summary = build_context(state)

    # Build messages
    system_msg = WEB_SEARCH_AGENT_PROMPT.messages[0].format()

    human_msg = WEB_SEARCH_AGENT_PROMPT.messages[1].format(
        symptoms=state["symptoms"],
        rag_confidence=rag_confidence,
        confidence_threshold=threshold,
        rag_gaps=rag_gaps_str,
        tavily_queries=tavily_queries_str,
        cluster_snapshot_summary=cluster_summary,
    )

    # Create and invoke the ReAct agent
    llm = _get_llm()
    tool = TavilyTool()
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

    web_search_results = _parse_web_search_output(final_ai_text)

    events.append(_make_event(
        EventType.AGENT_COMPLETE,
        f"Web Search Agent complete. Results: {len(web_search_results)}",
        {"result_count": len(web_search_results)},
    ))

    logger.info("Web Search Agent completed: %d results.", len(web_search_results))

    return {
        "web_search_results": web_search_results,
        "events": events,
    }
