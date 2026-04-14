"""Orchestrator LLM nodes — check_diagnosis_quality and update_todo_and_summarize.

Split from ``nodes.py`` to keep both files under the 500-line limit.
Imported and re-exported by ``nodes.py``.

Allowed imports: prompts/, models/, config/
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from backend.llm import get_llm_for_agent

from backend.agents.orchestrator.nodes_helpers import (
    _RETRY_GAPS_MARKER,
    _make_event,
    _write_todos,
)

from backend.models.contract.patching import PatchPlan, ValidationResult
from backend.models.contract.diagnosis import DiagnosisResult
from backend.models.contract.shared import QualityAssessment, TodoItem
from backend.models.event import EventType, StatusEvent
from backend.models.state import OrchestratorState
from backend.prompts.orchestrator import (
    ORCHESTRATOR_QUALITY_GATE_EXTRACT_PROMPT,
    ORCHESTRATOR_QUALITY_GATE_PROMPT,
    ORCHESTRATOR_SUMMARIZE_PROMPT,
)

logger = logging.getLogger(__name__)


# LLM helpers


def _get_llm(temperature: float = 0.1) -> ChatGroq:
    """Instantiate the Gemini 2.0 Flash LLM.

    Args:
        temperature: Sampling temperature for deterministic outputs.

    Returns:
        Configured ``ChatGroq`` instance.
    """
    return get_llm_for_agent("orchestrator")


def _clean_json(raw: str) -> str:
    """Strip markdown fences from an LLM JSON response.

    Args:
        raw: Raw LLM output possibly wrapped in ```json fences.

    Returns:
        Cleaned string suitable for ``json.loads()``.
    """
    text = raw.strip()
    for fence in ("```json", "```"):
        if text.startswith(fence):
            text = text[len(fence):].lstrip()
    if text.endswith("```"):
        text = text[:-3].rstrip()
    return text.strip()


# Todo-marking helper (used by update_todo_and_summarize)


def _mark_todos(
    items: list[TodoItem],
    diagnosis_result: DiagnosisResult | None,
    validation_result: ValidationResult | None,
    patch_plan: PatchPlan | None,
) -> list[TodoItem]:
    """Apply final status to each TodoItem based on session outcomes.

    Args:
        items: Original list of TodoItems.
        diagnosis_result: DiagnosisResult or None.
        validation_result: ValidationResult or None.
        patch_plan: PatchPlan or None.

    Returns:
        New list with ``status`` and ``result`` updated.
    """
    updated: list[TodoItem] = []
    for item in items:
        new_status = item.status
        result_text = item.result

        if item.id == "todo-1":
            if diagnosis_result is not None:
                new_status = "done"
                result_text = (
                    f"Diagnosed: {diagnosis_result.diagnosis[:120]} "
                    f"(confidence={diagnosis_result.confidence:.2f})"
                )
            else:
                new_status = "failed"
                result_text = "Diagnosis did not complete."

        elif item.id == "todo-2":
            if patch_plan is not None:
                new_status = "done"
                result_text = (
                    f"Patch plan: {len(patch_plan.steps)} steps. "
                    f"{patch_plan.rationale[:80]}"
                )
            elif diagnosis_result is not None:
                new_status = "failed"
                result_text = "Plan rejected or not generated."
            else:
                new_status = "failed"
                result_text = "Patch planning did not start."

        elif item.id == "todo-3":
            if validation_result is not None:
                new_status = "done"
                result_text = (
                    f"Execution complete. Validation passed={validation_result.passed}."
                )
            elif patch_plan is not None:
                new_status = "failed"
                result_text = "Execution did not complete (plan may have been rejected)."
            else:
                new_status = "failed"
                result_text = "Execution did not start."

        elif item.id == "todo-4":
            if validation_result is not None:
                new_status = "done" if validation_result.passed else "failed"
                resolved = len(validation_result.symptoms_resolved)
                remaining = len(validation_result.symptoms_remaining)
                result_text = (
                    f"Validation {'passed' if validation_result.passed else 'failed'}. "
                    f"{resolved} resolved, {remaining} remaining."
                )
            elif patch_plan is not None:
                new_status = "failed"
                result_text = "Validation did not run."
            else:
                new_status = "failed"
                result_text = "Validation did not start."

        updated.append(
            TodoItem(
                id=item.id,
                description=item.description,
                status=new_status,
                assigned_to=item.assigned_to,
                result=result_text,
            )
        )
    return updated


# Node 3 — check_diagnosis_quality


async def check_diagnosis_quality_node(state: OrchestratorState) -> dict:
    """Evaluate DiagnosisResult actionability using a two-call LLM pattern.

    Call 1 — ORCHESTRATOR_QUALITY_GATE_PROMPT: reasons aloud about each
      actionability criterion.
    Call 2 — ORCHESTRATOR_QUALITY_GATE_EXTRACT_PROMPT: extracts a
      structured QualityAssessment from the reasoning text.

    When the assessment fails, the gaps are encoded into ``failure_reason``
    using the ``_RETRY_GAPS_MARKER`` prefix so the routing edge and
    ``prepare_retry_context`` can read them without a new state field
    (OrchestratorState has no dedicated retry_context field — spec gap).

    When passing, sets ``current_phase="patching"``.

    Args:
        state: OrchestratorState with a populated ``diagnosis_result``.

    Returns:
        Partial state update: ``current_phase`` (if passing),
        ``failure_reason`` (if failing, prefixed gaps), ``events``.
    """
    _node = "check_diagnosis_quality"
    events: list[StatusEvent] = list(state.get("events") or [])
    dr = state.get("diagnosis_result")

    events.append(
        _make_event(
            _node,
            EventType.AGENT_START,
            "Orchestrator: evaluating diagnosis quality.",
        )
    )

    if dr is None:
        logger.error("check_diagnosis_quality: diagnosis_result is None.")
        gaps = ["DiagnosisResult was not produced by the Diagnosis subgraph."]
        events.append(
            _make_event(_node, EventType.AGENT_COMPLETE, "Quality check: FAILED (no result).")
        )
        return {
            "failure_reason": f"{_RETRY_GAPS_MARKER}{json.dumps(gaps)}",
            "events": events,
        }

    qa_inner = dr.quality_assessment
    retries = state.get("diagnosis_retries", 0)

    # Recover previous gaps from failure_reason transient carrier.
    previous_gaps: list[str] = []
    failure_raw = state.get("failure_reason") or ""
    if failure_raw.startswith(_RETRY_GAPS_MARKER):
        try:
            previous_gaps = json.loads(failure_raw[len(_RETRY_GAPS_MARKER):])
        except json.JSONDecodeError:
            pass

    evidence_str = "\n".join(f"  - {e}" for e in dr.evidence) or "  (none)"
    gaps_str = "\n".join(f"  - {g}" for g in dr.gaps) or "  (none)"
    llm = _get_llm(temperature=0.0)

    # Call 1: reasoning.
    msgs1 = ORCHESTRATOR_QUALITY_GATE_PROMPT.format_messages(
        diagnosis=dr.diagnosis,
        diagnosis_confidence=f"{dr.confidence:.2f}",
        evidence=evidence_str,
        gaps=gaps_str,
        qa_passed=qa_inner.passed,
        qa_confidence=f"{qa_inner.confidence:.2f}",
        qa_recommendation=qa_inner.recommendation,
        attempt_number=retries + 1,
        previous_gaps="\n".join(f"  - {g}" for g in previous_gaps) or "  (none)",
    )
    response1 = await llm.ainvoke(msgs1)
    reasoning: str = response1.content or ""

    events.append(
        _make_event(
            _node,
            EventType.AGENT_THINKING,
            reasoning[:600],
            {"reasoning_length": len(reasoning)},
        )
    )

    # Call 2: JSON extraction.
    msgs2 = ORCHESTRATOR_QUALITY_GATE_EXTRACT_PROMPT.format_messages(reasoning=reasoning)
    response2 = await llm.ainvoke(msgs2)
    raw_json = _clean_json(response2.content or "{}")

    try:
        data = json.loads(raw_json)
        qa = QualityAssessment(**data)
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        logger.warning("check_diagnosis_quality: JSON parse failed (%s); defaulting pass.", exc)
        qa = QualityAssessment(
            passed=True, confidence=0.7, gaps=[], recommendation="proceed"
        )

    logger.info(
        "check_diagnosis_quality: passed=%s, confidence=%.2f, gaps=%d.",
        qa.passed, qa.confidence, len(qa.gaps),
    )
    events.append(
        _make_event(
            _node,
            EventType.AGENT_COMPLETE,
            f"Quality gate: {'PASSED' if qa.passed else 'FAILED'} "
            f"(confidence={qa.confidence:.2f}, gaps={len(qa.gaps)}).",
            {
                "passed": qa.passed,
                "confidence": qa.confidence,
                "gap_count": len(qa.gaps),
                "recommendation": qa.recommendation,
            },
        )
    )

    if qa.passed:
        return {"current_phase": "patching", "failure_reason": None, "events": events}

    # Merge Orchestrator-level gaps with DiagnosisResult gaps.
    combined_gaps = list(qa.gaps)
    for g in dr.gaps:
        if g not in combined_gaps:
            combined_gaps.append(g)

    return {
        "failure_reason": f"{_RETRY_GAPS_MARKER}{json.dumps(combined_gaps)}",
        "events": events,
    }


# Node 6 — update_todo_and_summarize


async def update_todo_and_summarize_node(state: OrchestratorState) -> dict:
    """Mark todo items done/failed and produce the final session summary.

    Steps:
      1. Determine final status for each TodoItem from session outcomes.
      2. Write updated list to the TODO JSON file.
      3. Single LLM call: ORCHESTRATOR_SUMMARIZE_PROMPT → free prose summary.
      4. Emit AGENT_THINKING + AGENT_COMPLETE.

    Args:
        state: Full OrchestratorState at end of session.

    Returns:
        Partial state update: ``todo_items`` (updated), ``current_phase``
        ("done"), ``failure_reason`` cleared, ``events``.
    """
    _node = "update_todo_and_summarize"
    events: list[StatusEvent] = list(state.get("events") or [])

    events.append(
        _make_event(
            _node,
            EventType.AGENT_START,
            "Orchestrator: finalising session — updating TODOs and producing summary.",
        )
    )

    dr = state.get("diagnosis_result")
    vr = state.get("validation_result")
    pp = state.get("patch_plan")

    # Step 1 & 2: Mark and write todos.
    raw_items = list(state.get("todo_items") or [])
    updated_items = _mark_todos(raw_items, dr, vr, pp)
    file_path = state.get("todo_file_path", "")
    if file_path:
        try:
            _write_todos(file_path, updated_items)
            logger.info("update_todo_and_summarize: wrote updated TODOs to %s.", file_path)
        except OSError as exc:
            logger.warning("update_todo_and_summarize: could not write TODO file: %s.", exc)

    # Step 3: Build LLM context strings.
    diagnosis_summary = (
        f"Diagnosis: {dr.diagnosis}\nConfidence: {dr.confidence:.2f}\n"
        f"Evidence: {'; '.join(dr.evidence[:5])}\nGaps: {'; '.join(dr.gaps[:3]) or 'none'}"
        if dr
        else "Diagnosis was not completed."
    )

    if pp:
        steps_str = "\n".join(
            f"  {i+1}. {s.tool_name}({json.dumps(s.params, separators=(',', ':'))})"
            for i, s in enumerate(pp.steps)
        )
        patch_plan_summary = f"Rationale: {pp.rationale}\nSteps:\n{steps_str}"
    else:
        patch_plan_summary = "No patch plan was generated."

    if vr:
        validation_summary = (
            f"Validation: {'PASSED' if vr.passed else 'FAILED'}\n"
            f"Resolved: {'; '.join(vr.symptoms_resolved) or 'none'}\n"
            f"Remaining: {'; '.join(vr.symptoms_remaining) or 'none'}\n"
            f"Evidence: {vr.evidence[:200]}"
        )
    else:
        validation_summary = "Validation was not performed."

    todo_str = "\n".join(
        f"  [{i.status.upper()}] {i.description} → {i.result or '(no result)'}"
        for i in updated_items
    )

    llm = _get_llm(temperature=0.2)
    msgs = ORCHESTRATOR_SUMMARIZE_PROMPT.format_messages(
        session_id=state["session_id"],
        current_phase=state.get("current_phase", "done"),
        failure_reason=state.get("failure_reason") or "none",
        diagnosis_summary=diagnosis_summary,
        patch_plan_summary=patch_plan_summary,
        validation_summary=validation_summary,
        todo_items=todo_str,
        symptoms=state.get("symptoms", ""),
    )
    response = await llm.ainvoke(msgs)
    summary: str = response.content or "Session complete."

    logger.info("update_todo_and_summarize: summary=%d chars.", len(summary))

    events.append(
        _make_event(_node, EventType.AGENT_THINKING, summary[:400], {"summary_length": len(summary)})
    )
    events.append(
        _make_event(
            _node,
            EventType.AGENT_COMPLETE,
            summary,
            {
                "session_id": state["session_id"],
                "todos_done": sum(1 for i in updated_items if i.status == "done"),
                "todos_failed": sum(1 for i in updated_items if i.status == "failed"),
                "validation_passed": vr.passed if vr else None,
            },
        )
    )

    return {
        "current_phase": "done",
        "failure_reason": None,
        "todo_items": updated_items,
        "events": events,
    }
