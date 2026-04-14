"""Patch Supervisor nodes — plan, revise, and evaluate.

Three LangGraph nodes using the two-call LLM pattern (reasoning → JSON
extraction):

  1. ``patch_supervisor_plan_node``      → PatchPlan from DiagnosisResult
  2. ``patch_supervisor_revise_node``    → revised PatchPlan after HITL edits
  3. ``patch_supervisor_evaluate_node``  → QualityAssessment on ValidationResult

All prompts imported from ``backend.prompts.patch_supervisor``.

Allowed imports: prompts/, models/, config/
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from backend.llm import get_llm_for_agent


from backend.models.contract.patching import PatchPlan, PatchStep
from backend.models.contract.shared import QualityAssessment
from backend.models.event import EventType, StatusEvent
from backend.models.state import PatchingSubgraphState
from backend.prompts.patch_supervisor import (
    PATCH_SUPERVISOR_EVALUATE_EXTRACT_PROMPT,
    PATCH_SUPERVISOR_EVALUATE_PROMPT,
    PATCH_SUPERVISOR_PLAN_EXTRACT_PROMPT,
    PATCH_SUPERVISOR_PLAN_PROMPT,
    PATCH_SUPERVISOR_REVISE_EXTRACT_PROMPT,
    PATCH_SUPERVISOR_REVISE_PROMPT,
)

logger = logging.getLogger(__name__)

_TEAM = "patching"


# Helpers


def build_context(state: PatchingSubgraphState) -> dict[str, str]:
    """Assemble dynamic Layer-3 context strings for each supervisor prompt.

    Args:
        state: Current patching subgraph state.

    Returns:
        Dict with keys: diagnosis, diagnosis_confidence, evidence,
        cluster_snapshot_summary, original_plan, user_edits,
        validation_passed, symptoms_resolved, symptoms_remaining,
        validation_evidence, execution_summary.
    """
    dr = state.get("diagnosis_result")
    diagnosis_str = dr.diagnosis if dr else "No diagnosis available."
    confidence_str = f"{dr.confidence:.2f}" if dr else "0.00"
    evidence_str = "\n".join(f"  • {e}" for e in dr.evidence) if dr and dr.evidence else "None"
    cluster_summary = (
        f"Diagnosis confidence: {confidence_str}. "
        f"Gaps: {', '.join(dr.gaps) if dr and dr.gaps else 'none'}."
    )

    plan = state.get("patch_plan")
    original_plan_str = json.dumps(plan.model_dump(), indent=2) if plan else "No plan available."
    user_edits = state.get("user_edits") or {}
    user_edits_str = json.dumps(user_edits, indent=2) if user_edits else "No edits."

    vr = state.get("validation_result")
    validation_passed_str = str(vr.passed) if vr else "unknown"
    symptoms_resolved_str = (
        "\n".join(f"  ✓ {s}" for s in vr.symptoms_resolved) if vr and vr.symptoms_resolved else "None"
    )
    symptoms_remaining_str = (
        "\n".join(f"  ✗ {s}" for s in vr.symptoms_remaining) if vr and vr.symptoms_remaining else "None"
    )
    validation_evidence_str = vr.evidence if vr else "No validation evidence."

    exec_results = state.get("execution_results") or []
    execution_summary_str = (
        "\n".join(
            f"  Step {r.get('step_index','?')}: [{r.get('status','?')}] {r.get('detail','')[:120]}"
            for r in exec_results
        )
        if exec_results else "No execution results available."
    )

    return {
        "diagnosis": diagnosis_str,
        "diagnosis_confidence": confidence_str,
        "evidence": evidence_str,
        "cluster_snapshot_summary": cluster_summary,
        "original_plan": original_plan_str,
        "user_edits": user_edits_str,
        "validation_passed": validation_passed_str,
        "symptoms_resolved": symptoms_resolved_str,
        "symptoms_remaining": symptoms_remaining_str,
        "validation_evidence": validation_evidence_str,
        "execution_summary": execution_summary_str,
    }


def _make_event(
    agent_name: str,
    event_type: EventType,
    message: str,
    payload: dict[str, Any] | None = None,
) -> StatusEvent:
    """Create a StatusEvent for a patch supervisor node."""
    return StatusEvent(
        type=event_type,
        agent_name=agent_name,
        team=_TEAM,
        message=message,
        payload=payload,
        timestamp=datetime.now(tz=timezone.utc),
    )


def _get_llm(temperature: float = 0.1) -> ChatGroq:
    """Return a Gemini 2.0 Flash LLM instance for supervisor nodes."""
    return get_llm_for_agent("patch_supervisor")


def _clean_json(raw: str) -> str:
    """Strip markdown fences from an LLM JSON response."""
    raw = raw.strip()
    if raw.startswith("```"):
        parts = raw.split("```")
        raw = parts[1] if len(parts) >= 3 else parts[-1]
        raw = raw.lstrip("json").strip()
    return raw


def _fallback_plan(hint: str) -> PatchPlan:
    """Safe single-step PatchPlan returned when JSON extraction fails."""
    return PatchPlan(
        steps=[
            PatchStep(
                tool_name="restart_pod",
                params={"namespace": "default", "pod_name": "unknown"},
                description=f"FALLBACK: Extraction failed. Review manually for: {hint[:100]}",
            )
        ],
        rationale="Patch plan could not be extracted — JSON parse failed.",
    )


# Node 1 — patch_supervisor_plan


async def patch_supervisor_plan_node(state: PatchingSubgraphState) -> dict:
    """Produce a PatchPlan via two-call LLM pattern (reasoning → extraction).

    Emits AGENT_START, AGENT_THINKING, AGENT_COMPLETE.

    Args:
        state: PatchingSubgraphState with ``diagnosis_result`` populated.

    Returns:
        Partial state update: ``patch_plan``, ``events``.
    """
    _node = "patch_supervisor_plan"
    events: list[StatusEvent] = list(state.get("events") or [])
    events.append(_make_event(_node, EventType.AGENT_START, "Patch Supervisor: planning remediation steps"))

    llm = _get_llm()
    ctx = build_context(state)

    r1 = await llm.ainvoke(PATCH_SUPERVISOR_PLAN_PROMPT.format_messages(
        diagnosis=ctx["diagnosis"],
        diagnosis_confidence=ctx["diagnosis_confidence"],
        evidence=ctx["evidence"],
        cluster_snapshot_summary=ctx["cluster_snapshot_summary"],
    ))
    reasoning: str = r1.content or ""
    events.append(_make_event(_node, EventType.AGENT_THINKING, reasoning[:800],
                              {"reasoning_length": len(reasoning)}))

    r2 = await llm.ainvoke(PATCH_SUPERVISOR_PLAN_EXTRACT_PROMPT.format_messages(reasoning=reasoning))
    raw_json = _clean_json(r2.content or "{}")

    dr = state.get("diagnosis_result")
    hint = dr.diagnosis if dr else ""
    try:
        data = json.loads(raw_json)
        patch_plan = PatchPlan(
            steps=[PatchStep(**s) for s in data.get("steps", [])],
            rationale=data.get("rationale", "No rationale extracted."),
        )
    except Exception as exc:
        logger.warning("Plan node: JSON parse failed (%s); fallback plan.", exc)
        patch_plan = _fallback_plan(hint)

    events.append(_make_event(
        _node, EventType.AGENT_COMPLETE,
        f"Patch plan ready: {len(patch_plan.steps)} step(s).",
        {"step_count": len(patch_plan.steps), "tools": [s.tool_name for s in patch_plan.steps]},
    ))
    logger.info("Patch plan: %d step(s): %s.", len(patch_plan.steps),
                [s.tool_name for s in patch_plan.steps])
    return {"patch_plan": patch_plan, "events": events}


# Node 2 — patch_supervisor_revise


async def patch_supervisor_revise_node(state: PatchingSubgraphState) -> dict:
    """Apply user HITL edits to a PatchPlan via two-call LLM pattern.

    Emits AGENT_START, AGENT_THINKING, AGENT_COMPLETE.

    Args:
        state: PatchingSubgraphState with ``patch_plan`` and ``user_edits``.

    Returns:
        Partial state update: revised ``patch_plan``, ``events``.
    """
    _node = "patch_supervisor_revise"
    events: list[StatusEvent] = list(state.get("events") or [])
    events.append(_make_event(_node, EventType.AGENT_START, "Patch Supervisor: applying user edits to plan"))

    llm = _get_llm()
    ctx = build_context(state)

    r1 = await llm.ainvoke(PATCH_SUPERVISOR_REVISE_PROMPT.format_messages(
        original_plan=ctx["original_plan"],
        user_edits=ctx["user_edits"],
        diagnosis=ctx["diagnosis"],
        evidence=ctx["evidence"],
    ))
    reasoning: str = r1.content or ""
    events.append(_make_event(_node, EventType.AGENT_THINKING, reasoning[:800],
                              {"reasoning_length": len(reasoning)}))

    r2 = await llm.ainvoke(PATCH_SUPERVISOR_REVISE_EXTRACT_PROMPT.format_messages(reasoning=reasoning))
    raw_json = _clean_json(r2.content or "{}")

    dr = state.get("diagnosis_result")
    hint = dr.diagnosis if dr else ""
    try:
        data = json.loads(raw_json)
        revised_plan = PatchPlan(
            steps=[PatchStep(**s) for s in data.get("steps", [])],
            rationale=data.get("rationale", "Revised plan."),
        )
    except Exception as exc:
        logger.warning("Revise node: JSON parse failed (%s); retaining original plan.", exc)
        revised_plan = state.get("patch_plan") or _fallback_plan(hint)

    events.append(_make_event(
        _node, EventType.AGENT_COMPLETE,
        f"Revised plan ready: {len(revised_plan.steps)} step(s).",
        {"step_count": len(revised_plan.steps), "tools": [s.tool_name for s in revised_plan.steps]},
    ))
    logger.info("Revise: %d step(s).", len(revised_plan.steps))
    return {"patch_plan": revised_plan, "events": events}


# Node 3 — patch_supervisor_evaluate


async def patch_supervisor_evaluate_node(state: PatchingSubgraphState) -> dict:
    """Evaluate the ValidationResult and produce a QualityAssessment.

    Emits AGENT_START, AGENT_THINKING, AGENT_COMPLETE.

    Args:
        state: PatchingSubgraphState with ``validation_result`` and
            ``execution_results`` populated.

    Returns:
        Partial state update: ``quality_assessment``, updated
        ``validation_result`` (with QA embedded), and ``events``.
    """
    _node = "patch_supervisor_evaluate"
    events: list[StatusEvent] = list(state.get("events") or [])
    events.append(_make_event(_node, EventType.AGENT_START, "Patch Supervisor: evaluating validation results"))

    llm = _get_llm(temperature=0.0)
    ctx = build_context(state)

    r1 = await llm.ainvoke(PATCH_SUPERVISOR_EVALUATE_PROMPT.format_messages(
        diagnosis=ctx["diagnosis"],
        evidence=ctx["evidence"],
        validation_passed=ctx["validation_passed"],
        symptoms_resolved=ctx["symptoms_resolved"],
        symptoms_remaining=ctx["symptoms_remaining"],
        validation_evidence=ctx["validation_evidence"],
        execution_summary=ctx["execution_summary"],
    ))
    reasoning: str = r1.content or ""
    events.append(_make_event(_node, EventType.AGENT_THINKING, reasoning[:800],
                              {"reasoning_length": len(reasoning)}))

    r2 = await llm.ainvoke(
        PATCH_SUPERVISOR_EVALUATE_EXTRACT_PROMPT.format_messages(reasoning=reasoning)
    )
    raw_json = _clean_json(r2.content or "{}")

    try:
        qa = QualityAssessment(**json.loads(raw_json))
    except Exception as exc:
        logger.warning("Evaluate node: JSON parse failed (%s); fallback QA.", exc)
        vr = state.get("validation_result")
        passed = bool(vr and vr.passed)
        qa = QualityAssessment(
            passed=passed, confidence=0.5,
            gaps=["QA extraction failed."],
            recommendation="proceed" if passed else "retry",
        )

    status_label = "PASSED" if qa.passed else f"FAILED ({qa.recommendation})"
    events.append(_make_event(
        _node, EventType.AGENT_COMPLETE,
        f"Evaluation: {status_label}. Confidence: {qa.confidence:.2f}",
        {"passed": qa.passed, "confidence": qa.confidence,
         "recommendation": qa.recommendation, "gaps": qa.gaps},
    ))

    vr = state.get("validation_result")
    updates: dict[str, Any] = {"quality_assessment": qa, "events": events}
    if vr is not None:
        updates["validation_result"] = vr.model_copy(update={"quality_assessment": qa})

    logger.info("Evaluate: passed=%s, confidence=%.2f, rec=%s.",
                qa.passed, qa.confidence, qa.recommendation)
    return updates
