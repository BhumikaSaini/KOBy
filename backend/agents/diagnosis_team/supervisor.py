"""Diagnosis Supervisor nodes.

Contains the four nodes owned by the Diagnosis Supervisor:

  1. ``diagnosis_supervisor_plan_node``
     Two-call LLM pattern: reasoning call → JSON extraction call.
     Produces ``DiagnosisStrategy`` (rag_queries, tavily_queries,
     confidence_threshold).

  2. ``check_rag_confidence_node``
     No LLM.  Reads ``rag_confidence`` from state.  The graph's conditional
     edge function (in graph.py) uses this to route to web_search_agent or
     diagnosis_supervisor_synthesize.  This node itself is a pass-through
     that emits a AGENT_THINKING event for observability.

  3. ``diagnosis_supervisor_synthesize_node``
     Two-call LLM pattern: reasoning call → JSON extraction call.
     Combines cluster snapshot + RAG results + web search results into
     a ``DiagnosisResult``.

  4. ``self_validate_diagnosis_node``
     Single LLM call using an inline validation prompt.  Independently
     assesses whether the ``DiagnosisResult`` is actionable.  Updates the
     top-level ``quality_assessment`` in state.  The graph's conditional
     edge routes back to rag_agent on failure (max 1 internal retry).

Design notes:
  - ``self_validate_diagnosis`` uses an inline prompt because no dedicated
    prompt constant is exported from prompts/diagnosis_supervisor.py for
    this node.  This is a known spec gap — recorded in BUILD_TRACKER.md.
  - The ``check_rag_confidence`` node does not route itself; routing is
    handled by ``_route_rag_confidence`` in graph.py.

Allowed imports: prompts/, models/, config/
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from backend.llm import get_llm_for_agent


from backend.models.contract.diagnosis import DiagnosisResult, DiagnosisStrategy
from backend.models.contract.shared import QualityAssessment
from backend.models.event import EventType, StatusEvent
from backend.models.state import DiagnosisSubgraphState
from backend.prompts.diagnosis_supervisor import (
    DIAGNOSIS_SUPERVISOR_PLAN_EXTRACT_PROMPT,
    DIAGNOSIS_SUPERVISOR_PLAN_PROMPT,
    DIAGNOSIS_SUPERVISOR_SYNTHESIZE_EXTRACT_PROMPT,
    DIAGNOSIS_SUPERVISOR_SYNTHESIZE_PROMPT,
)

logger = logging.getLogger(__name__)

# Shared constants

_TEAM = "troubleshoot"

# Inline self-validation system prompt (spec gap — no dedicated prompt export)
_SELF_VALIDATE_SYSTEM = """\
You are an independent quality reviewer for Kubernetes diagnosis reports.

You will receive a DiagnosisResult in JSON form.  Your job is to determine
whether it is sufficiently actionable for a patching team to act on.

Evaluate:
1. Is the root cause statement specific (not just restating the symptom)?
2. Does the evidence list contain at least one concrete fact (log line, event,
   resource state) — not inferences?
3. Is the confidence score consistent with the strength of the evidence?
4. Are the gaps realistic and addressable?

Return ONLY a JSON object matching this schema — no markdown fences:
{{
  "passed": <true|false>,
  "confidence": <float 0.0-1.0>,
  "gaps": ["<gap 1>", ...],
  "recommendation": "<proceed|retry|escalate>"
}}

Rules:
- passed=true only when root cause is specific AND evidence contains at least
  2 concrete facts AND confidence >= 0.6.
- recommendation "proceed" when passed=true.
- recommendation "retry" when passed=false and evidence or specificity could
  be improved by re-querying.
- recommendation "escalate" when passed=false and gaps cannot be addressed
  through more retrieval (e.g. data simply not present in the cluster).
- Output ONLY the JSON object.
"""


# Helpers


def build_context(state: DiagnosisSubgraphState) -> str:
    """Build a serialised cluster context for the supervisor's prompts.

    Combines the raw tool results and the findings summary from the cluster
    snapshot into a single formatted string.

    Args:
        state: Current diagnosis subgraph state.

    Returns:
        JSON-formatted context string (max 4 000 characters).
    """
    snapshot = state.get("cluster_snapshot") or {}
    findings = snapshot.get("_findings_summary", "")
    tool_results = {k: v for k, v in snapshot.items() if not k.startswith("_")}
    ctx = {"findings_summary": findings, "raw_tool_results": tool_results}
    serialised = json.dumps(ctx, indent=2, default=str)
    return serialised[:4000]


def _make_event(
    agent_name: str,
    event_type: EventType,
    message: str,
    payload: dict[str, Any] | None = None,
) -> StatusEvent:
    """Construct a StatusEvent for a supervisor node.

    Args:
        agent_name: Canonical name of the emitting node.
        event_type: The event category.
        message: Human-readable summary for the UI timeline.
        payload: Optional structured data.

    Returns:
        Populated ``StatusEvent``.
    """
    return StatusEvent(
        type=event_type,
        agent_name=agent_name,
        team=_TEAM,
        message=message,
        payload=payload,
        timestamp=datetime.now(tz=timezone.utc),
    )


def _get_llm(temperature: float = 0.1) -> ChatGroq:
    """Instantiate the Gemini 2.0 Flash LLM for supervisor nodes.

    Args:
        temperature: Sampling temperature.  Lower values produce more
            deterministic structured outputs.

    Returns:
        Configured ``ChatGroq`` instance.
    """
    return get_llm_for_agent("diagnosis_supervisor")


def _clean_json(raw: str) -> str:
    """Strip markdown fences and whitespace from an LLM JSON response.

    Args:
        raw: Raw LLM output that may contain ```json ... ``` fences.

    Returns:
        Cleaned string ready for ``json.loads``.
    """
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("```", 2)[-1] if "```" in raw[3:] else raw[3:]
        raw = raw.lstrip("json").strip()
        if raw.endswith("```"):
            raw = raw[:-3].strip()
    return raw


# Node 1 — diagnosis_supervisor_plan


async def diagnosis_supervisor_plan_node(state: DiagnosisSubgraphState) -> dict:
    """Produce a DiagnosisStrategy via two LLM calls (plan node).

    Call 1: DIAGNOSIS_SUPERVISOR_PLAN_PROMPT → free-form reasoning.
    Call 2: DIAGNOSIS_SUPERVISOR_PLAN_EXTRACT_PROMPT → DiagnosisStrategy JSON.

    Emits AGENT_START, AGENT_THINKING (call 1 reasoning), AGENT_COMPLETE.

    Args:
        state: Current diagnosis subgraph state.  Uses ``symptoms``,
            ``cluster_snapshot``, and ``retry_context``.

    Returns:
        Partial state update with ``diagnosis_strategy`` and ``events``.
    """
    _node = "diagnosis_supervisor_plan"
    events: list[StatusEvent] = list(state.get("events") or [])
    events.append(_make_event(_node, EventType.AGENT_START, "Diagnosis Supervisor: formulating research strategy"))

    llm = _get_llm()
    cluster_ctx = build_context(state)
    retry_ctx_str = "\n".join(state.get("retry_context") or []) or "None"

    # Call 1: reasoning
    plan_msgs = DIAGNOSIS_SUPERVISOR_PLAN_PROMPT.format_messages(
        symptoms=state["symptoms"],
        cluster_snapshot=cluster_ctx,
        retry_context=retry_ctx_str,
    )
    response1 = await llm.ainvoke(plan_msgs)
    reasoning: str = response1.content or ""

    events.append(_make_event(
        _node, EventType.AGENT_THINKING, reasoning[:800], {"reasoning_length": len(reasoning)}
    ))

    # Call 2: JSON extraction
    extract_msgs = DIAGNOSIS_SUPERVISOR_PLAN_EXTRACT_PROMPT.format_messages(reasoning=reasoning)
    response2 = await llm.ainvoke(extract_msgs)
    raw_json = _clean_json(response2.content or "{}")

    strategy: DiagnosisStrategy
    try:
        data = json.loads(raw_json)
        strategy = DiagnosisStrategy(**data)
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        logger.warning("Plan node: JSON parse failed (%s); using fallback strategy.", exc)
        strategy = DiagnosisStrategy(
            rag_queries=[state["symptoms"][:200], f"kubernetes {state['symptoms'][:100]}"],
            tavily_queries=[f"kubernetes {state['symptoms'][:150]}"],
            cluster_resources_to_inspect=[],
            confidence_threshold=0.7,
        )

    events.append(_make_event(
        _node,
        EventType.AGENT_COMPLETE,
        f"Research strategy ready. {len(strategy.rag_queries)} RAG queries, threshold={strategy.confidence_threshold}",
        {
            "rag_query_count": len(strategy.rag_queries),
            "tavily_query_count": len(strategy.tavily_queries),
            "confidence_threshold": strategy.confidence_threshold,
        },
    ))

    logger.info("Plan node: strategy with %d RAG queries, threshold=%.2f.", len(strategy.rag_queries), strategy.confidence_threshold)

    return {"diagnosis_strategy": strategy, "events": events}


# Node 2 — check_rag_confidence


async def check_rag_confidence_node(state: DiagnosisSubgraphState) -> dict:
    """Emit an observability event for the RAG confidence gate.

    This node itself does no routing — the conditional edge function
    ``_route_rag_confidence`` in graph.py performs the routing based on
    the values already in state.  This node exists so the confidence check
    appears in the SSE event feed.

    Args:
        state: Current diagnosis subgraph state.

    Returns:
        Partial state update with updated ``events``.
    """
    _node = "check_rag_confidence"
    events: list[StatusEvent] = list(state.get("events") or [])

    rag_confidence = state.get("rag_confidence") or 0.0
    strategy = state.get("diagnosis_strategy")
    threshold = strategy.confidence_threshold if strategy else 0.7
    meets = rag_confidence >= threshold

    events.append(_make_event(
        _node,
        EventType.AGENT_THINKING,
        f"RAG confidence {rag_confidence:.2f} {'≥' if meets else '<'} threshold {threshold:.2f}. "
        f"{'Proceeding to synthesis.' if meets else 'Invoking web search.'}",
        {"rag_confidence": rag_confidence, "threshold": threshold, "meets_threshold": meets},
    ))

    return {"events": events}


# Node 3 — diagnosis_supervisor_synthesize


async def diagnosis_supervisor_synthesize_node(state: DiagnosisSubgraphState) -> dict:
    """Synthesise all evidence into a DiagnosisResult via two LLM calls.

    Call 1: DIAGNOSIS_SUPERVISOR_SYNTHESIZE_PROMPT → reasoning text.
    Call 2: DIAGNOSIS_SUPERVISOR_SYNTHESIZE_EXTRACT_PROMPT → DiagnosisResult JSON.

    The extracted DiagnosisResult embeds a ``quality_assessment`` produced
    inline by the LLM during reasoning.

    Emits AGENT_START, AGENT_THINKING, AGENT_COMPLETE.

    Args:
        state: Current diagnosis subgraph state.  Uses ``symptoms``,
            ``cluster_snapshot``, ``rag_results``, ``web_search_results``.

    Returns:
        Partial state update with ``diagnosis_result`` and ``events``.
    """
    _node = "diagnosis_supervisor_synthesize"
    events: list[StatusEvent] = list(state.get("events") or [])
    events.append(_make_event(_node, EventType.AGENT_START, "Diagnosis Supervisor: synthesising evidence"))

    llm = _get_llm()
    cluster_ctx = build_context(state)

    # Format RAG results
    rag_results = state.get("rag_results") or []
    rag_str = json.dumps(rag_results, indent=2, default=str)[:3000] if rag_results else "No RAG results."

    # Format web search results
    web_results = state.get("web_search_results") or []
    web_str = json.dumps(web_results, indent=2, default=str)[:2000] if web_results else "Web search was not invoked."

    # Call 1: reasoning
    synth_msgs = DIAGNOSIS_SUPERVISOR_SYNTHESIZE_PROMPT.format_messages(
        symptoms=state["symptoms"],
        cluster_snapshot=cluster_ctx,
        rag_results=rag_str,
        web_search_results=web_str,
    )
    response1 = await llm.ainvoke(synth_msgs)
    reasoning: str = response1.content or ""

    events.append(_make_event(
        _node, EventType.AGENT_THINKING, reasoning[:800], {"reasoning_length": len(reasoning)}
    ))

    # Call 2: JSON extraction
    extract_msgs = DIAGNOSIS_SUPERVISOR_SYNTHESIZE_EXTRACT_PROMPT.format_messages(reasoning=reasoning)
    response2 = await llm.ainvoke(extract_msgs)
    raw_json = _clean_json(response2.content or "{}")

    diagnosis_result: DiagnosisResult
    try:
        data = json.loads(raw_json)
        # Ensure quality_assessment is present
        if "quality_assessment" not in data:
            data["quality_assessment"] = {
                "passed": False,
                "confidence": data.get("confidence", 0.0),
                "gaps": data.get("gaps", ["Quality assessment missing from extraction."]),
                "recommendation": "retry",
            }
        diagnosis_result = DiagnosisResult(**data)
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        logger.warning("Synthesize node: JSON parse failed (%s); creating fallback result.", exc)
        qa = QualityAssessment(
            passed=False,
            confidence=0.0,
            gaps=["Synthesis extraction failed; raw reasoning available."],
            recommendation="retry",
        )
        diagnosis_result = DiagnosisResult(
            diagnosis=reasoning[:500] if reasoning else "Synthesis failed.",
            confidence=0.0,
            evidence=["Raw reasoning captured."],
            gaps=["Structured extraction failed."],
            quality_assessment=qa,
        )

    events.append(_make_event(
        _node,
        EventType.AGENT_COMPLETE,
        f"Synthesis complete. Diagnosis confidence: {diagnosis_result.confidence:.2f}",
        {"confidence": diagnosis_result.confidence, "evidence_count": len(diagnosis_result.evidence)},
    ))

    logger.info(
        "Synthesize node: diagnosis='%s…', confidence=%.2f.",
        diagnosis_result.diagnosis[:80],
        diagnosis_result.confidence,
    )

    return {"diagnosis_result": diagnosis_result, "events": events}


# Node 4 — self_validate_diagnosis


async def self_validate_diagnosis_node(state: DiagnosisSubgraphState) -> dict:
    """Independently validate the DiagnosisResult quality via a single LLM call.

    Uses an inline validation prompt (see ``_SELF_VALIDATE_SYSTEM``) to
    provide a second-opinion QualityAssessment.  The result is stored in
    the top-level ``quality_assessment`` field of the state.

    The graph's conditional edge (``_route_after_validation`` in graph.py)
    routes back to ``rag_agent`` when ``passed=False`` and this is the first
    validation attempt; otherwise routes to END.

    Note — inline prompt rationale:
        No dedicated self-validation prompt constant is exported from
        ``prompts/diagnosis_supervisor.py``.  An inline prompt is used here
        instead of modifying the step-6 prompts file.

    Emits AGENT_START, AGENT_THINKING, AGENT_COMPLETE.

    Args:
        state: Current diagnosis subgraph state.  Uses ``diagnosis_result``.

    Returns:
        Partial state update with ``quality_assessment`` and ``events``.
    """
    _node = "self_validate_diagnosis"
    events: list[StatusEvent] = list(state.get("events") or [])
    events.append(_make_event(_node, EventType.AGENT_START, "Self-validating diagnosis quality"))

    diagnosis_result = state.get("diagnosis_result")

    if diagnosis_result is None:
        logger.warning("Self-validate: no diagnosis_result in state.")
        qa = QualityAssessment(
            passed=False,
            confidence=0.0,
            gaps=["No diagnosis result was produced."],
            recommendation="retry",
        )
        events.append(_make_event(
            _node, EventType.AGENT_COMPLETE, "Validation failed: no result to evaluate"
        ))
        return {"quality_assessment": qa, "events": events}

    # LLM call — independent quality check
    llm = _get_llm(temperature=0.0)
    result_json = json.dumps(diagnosis_result.model_dump(), indent=2, default=str)

    messages = [
        SystemMessage(content=_SELF_VALIDATE_SYSTEM),
        HumanMessage(content=f"DiagnosisResult to evaluate:\n\n{result_json}"),
    ]

    response = await llm.ainvoke(messages)
    raw_json = _clean_json(response.content or "{}")

    events.append(_make_event(
        _node, EventType.AGENT_THINKING, raw_json[:400], {"validation_response": raw_json[:400]}
    ))

    qa: QualityAssessment
    try:
        data = json.loads(raw_json)
        qa = QualityAssessment(**data)
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        logger.warning("Self-validate: JSON parse failed (%s); using embedded QA.", exc)
        # Fall back to the quality_assessment embedded in the diagnosis_result
        qa = diagnosis_result.quality_assessment

    status_label = "PASSED" if qa.passed else f"FAILED ({qa.recommendation})"
    events.append(_make_event(
        _node,
        EventType.AGENT_COMPLETE,
        f"Self-validation: {status_label}. Confidence: {qa.confidence:.2f}",
        {"passed": qa.passed, "confidence": qa.confidence, "gaps": qa.gaps},
    ))

    logger.info("Self-validate: passed=%s, confidence=%.2f.", qa.passed, qa.confidence)

    return {"quality_assessment": qa, "events": events}
