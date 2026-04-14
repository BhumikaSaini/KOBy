"""Patch Validator — ReAct agent that verifies cluster symptom resolution.

Uses ``create_react_agent`` with 11 MCP read tool wrappers (defined in
``patch_validator_tools.py``) to independently confirm that the original
symptoms are no longer present in the updated in-memory cluster state.

After the agent run, the final AI message is parsed for a ``VALIDATION
RESULT`` block and a ``ValidationResult`` Pydantic model is constructed.
The embedded ``quality_assessment`` is a placeholder — it is replaced by
``patch_supervisor_evaluate_node`` in the next step.

Max iterations: 5 (enforced via ``recursion_limit=11``).

Split rationale (modularization rule):
  MCP tool wrapper classes live in ``patch_validator_tools.py``.
  This file contains only the node function, output parsing, and helpers.

Allowed imports: prompts/, models/, mcp/client, config/,
                 agents/patching_team/patch_validator_tools
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from backend.llm import get_llm_for_agent
from langgraph.prebuilt import create_react_agent

from backend.agents.patching_team.patch_validator_tools import build_mcp_read_tools

from backend.models.contract.patching import ValidationResult
from backend.models.contract.shared import QualityAssessment
from backend.models.event import EventType, StatusEvent
from backend.models.state import PatchingSubgraphState
from backend.prompts.patch_validator import PATCH_VALIDATOR_PROMPT

logger = logging.getLogger(__name__)

# Constants

_AGENT_NAME = "patch_validator"
_TEAM = "patching"
_MAX_ITERATIONS = 5
_RECURSION_LIMIT = _MAX_ITERATIONS * 2 + 1

_VERDICT_RE = re.compile(r"Verdict:\s*(PASSED|FAILED)", re.IGNORECASE)
_RESOLVED_RE = re.compile(r"✓\s*(.+?):\s*resolved\s*[—\-–]\s*(.+?)(?:\n|$)", re.IGNORECASE)
_REMAINING_RE = re.compile(r"✗\s*(.+?):\s*NOT resolved\s*[—\-–]\s*(.+?)(?:\n|$)", re.IGNORECASE)
_EVIDENCE_RE = re.compile(
    r"Evidence summary:\s*\n(.*?)(?:\nVerdict:|$)", re.IGNORECASE | re.DOTALL
)


# Helpers


def build_context(state: PatchingSubgraphState) -> dict[str, str]:
    """Assemble dynamic prompt context for the Patch Validator.

    Args:
        state: Current patching subgraph state.

    Returns:
        Dict with keys: original_symptoms, executed_patch_plan,
        execution_results.
    """
    dr = state.get("diagnosis_result")
    original_symptoms = dr.diagnosis if dr else "Unknown symptoms."

    plan = state.get("patch_plan")
    if plan:
        lines = [f"Rationale: {plan.rationale}", "Steps:"]
        for i, step in enumerate(plan.steps):
            import json
            lines.append(
                f"  {i + 1}. [{step.tool_name}] {step.description} "
                f"— params: {json.dumps(step.params)}"
            )
        executed_patch_plan = "\n".join(lines)
    else:
        executed_patch_plan = "No patch plan available."

    exec_results = state.get("execution_results") or []
    execution_results_str = (
        "\n".join(
            f"  Step {r.get('step_index','?')}: [{r.get('status','?')}] {r.get('detail','')[:100]}"
            for r in exec_results
        )
        if exec_results else "No execution results."
    )

    return {
        "original_symptoms": original_symptoms,
        "executed_patch_plan": executed_patch_plan,
        "execution_results": execution_results_str,
    }


def _make_event(
    event_type: EventType,
    message: str,
    payload: dict[str, Any] | None = None,
) -> StatusEvent:
    """Create a StatusEvent for the Patch Validator."""
    return StatusEvent(
        type=event_type,
        agent_name=_AGENT_NAME,
        team=_TEAM,
        message=message,
        payload=payload,
        timestamp=datetime.now(tz=timezone.utc),
    )


def _get_llm() -> ChatGroq:
    """Return a Gemini 2.0 Flash LLM instance for the Patch Validator."""
    return get_llm_for_agent("patch_validator")


def _parse_validation_result(text: str, diagnosis_str: str) -> ValidationResult:
    """Parse a ValidationResult from the agent's final output message.

    Looks for the ``VALIDATION RESULT`` section produced by the prompt.
    Returns a conservative FAILED result when parsing fails.

    Args:
        text: Content of the final AI message from the agent run.
        diagnosis_str: Original diagnosis string, used in fallback.

    Returns:
        Populated ``ValidationResult``.  The embedded ``quality_assessment``
        is a placeholder replaced by ``patch_supervisor_evaluate_node``.
    """
    def _placeholder_qa(passed: bool) -> QualityAssessment:
        return QualityAssessment(
            passed=passed,
            confidence=0.8 if passed else 0.3,
            gaps=[] if passed else [f"Symptom not resolved."],
            recommendation="proceed" if passed else "retry",
        )

    if not text:
        return ValidationResult(
            passed=False,
            symptoms_resolved=[],
            symptoms_remaining=[diagnosis_str[:200]],
            evidence="Validator produced no output.",
            quality_assessment=_placeholder_qa(False),
        )

    verdict_match = _VERDICT_RE.search(text)
    passed = bool(verdict_match and verdict_match.group(1).upper() == "PASSED")

    symptoms_resolved = [
        f"{m.group(1).strip()}: {m.group(2).strip()}"
        for m in _RESOLVED_RE.finditer(text)
    ]
    symptoms_remaining = [
        f"{m.group(1).strip()}: {m.group(2).strip()}"
        for m in _REMAINING_RE.finditer(text)
    ]

    # Conservative override: PASSED with remaining symptoms → FAILED
    if passed and symptoms_remaining:
        logger.warning("Patch Validator: PASSED with symptoms_remaining — overriding to FAILED.")
        passed = False

    evidence_match = _EVIDENCE_RE.search(text)
    evidence = evidence_match.group(1).strip() if evidence_match else text[:500]

    # Fallback when no structured symptoms found
    if not symptoms_resolved and not symptoms_remaining:
        if passed:
            symptoms_resolved = [diagnosis_str[:200]]
        else:
            symptoms_remaining = [diagnosis_str[:200]]

    return ValidationResult(
        passed=passed,
        symptoms_resolved=symptoms_resolved,
        symptoms_remaining=symptoms_remaining,
        evidence=evidence,
        quality_assessment=_placeholder_qa(passed),
    )


def _extract_tool_events(messages: list[BaseMessage]) -> list[StatusEvent]:
    """Build TOOL_CALL and TOOL_RESULT events from the agent message history.

    Args:
        messages: Full list of messages from the completed agent run.

    Returns:
        List of ``StatusEvent`` objects for tool calls and results.
    """
    tool_events: list[StatusEvent] = []
    for msg in messages:
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            for tc in msg.tool_calls:
                args = tc.get("args", {})
                tool_events.append(_make_event(
                    EventType.TOOL_CALL,
                    f"Validator: {tc.get('name', 'tool')}({', '.join(f'{k}={v}' for k,v in args.items())})",
                    {"tool": tc.get("name"), "params": args},
                ))
        elif isinstance(msg, ToolMessage):
            tool_events.append(_make_event(
                EventType.TOOL_RESULT,
                "Validator tool result received",
                {"content_preview": (msg.content or "")[:300]},
            ))
    return tool_events


# Node function


async def patch_validator_node(state: PatchingSubgraphState) -> dict:
    """Verify cluster symptom resolution via a ``create_react_agent`` run.

    Creates the agent with all 11 MCP read tool wrappers, formats the
    initial prompt from execution context, invokes the agent up to 5
    iterations, and parses the final message for a ValidationResult.

    Emits AGENT_START, TOOL_CALL + TOOL_RESULT per read, AGENT_COMPLETE.

    Args:
        state: PatchingSubgraphState with ``execution_results`` and
            ``diagnosis_result`` populated.

    Returns:
        Partial state update: ``validation_result``, ``events``.
    """
    events: list[StatusEvent] = list(state.get("events") or [])
    events.append(_make_event(EventType.AGENT_START, "Patch Validator: verifying cluster symptom resolution."))

    ctx = build_context(state)

    system_msg = PATCH_VALIDATOR_PROMPT.messages[0].format()
    human_msg = PATCH_VALIDATOR_PROMPT.messages[1].format(
        original_symptoms=ctx["original_symptoms"],
        executed_patch_plan=ctx["executed_patch_plan"],
        execution_results=ctx["execution_results"],
    )

    llm = _get_llm()
    tools = build_mcp_read_tools()
    agent = create_react_agent(llm, tools)

    result = await agent.ainvoke(
        {"messages": [system_msg, human_msg]},
        config={"recursion_limit": _RECURSION_LIMIT},
    )

    all_messages: list[BaseMessage] = result.get("messages", [])
    events.extend(_extract_tool_events(all_messages))

    final_ai_text = ""
    for msg in reversed(all_messages):
        if isinstance(msg, AIMessage) and not getattr(msg, "tool_calls", None):
            final_ai_text = msg.content or ""
            break

    dr = state.get("diagnosis_result")
    diagnosis_str = dr.diagnosis if dr else "Unknown"
    validation_result = _parse_validation_result(final_ai_text, diagnosis_str)

    status_label = "PASSED" if validation_result.passed else "FAILED"
    events.append(_make_event(
        EventType.AGENT_COMPLETE,
        f"Patch Validator: {status_label}. "
        f"Resolved: {len(validation_result.symptoms_resolved)}, "
        f"Remaining: {len(validation_result.symptoms_remaining)}.",
        {
            "passed": validation_result.passed,
            "symptoms_resolved": validation_result.symptoms_resolved,
            "symptoms_remaining": validation_result.symptoms_remaining,
        },
    ))

    logger.info(
        "Patch Validator: passed=%s, resolved=%d, remaining=%d.",
        validation_result.passed,
        len(validation_result.symptoms_resolved),
        len(validation_result.symptoms_remaining),
    )

    return {"validation_result": validation_result, "events": events}
