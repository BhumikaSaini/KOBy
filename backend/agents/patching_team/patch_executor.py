"""Patch Executor — minimal ReAct agent for MCP write tool execution.

Implements the Patch Executor as a deterministic step iterator with a
selective LLM fallback.  The LLM is consulted ONLY when a step fails, not
on normal successful steps — this is the "minimal ReAct" pattern.

Normal execution path (no LLM):
  for each PatchStep in PatchPlan.steps:
    emit TOOL_CALL
    result = mcp_client.call_tool(step.tool_name, step.params)
    emit TOOL_RESULT
    record {step_index, status="success", detail=...} in execution_results

Failure path (ReAct activates):
  1. Emit AGENT_THINKING with the error.
  2. Call the LLM with PATCH_EXECUTOR_FAILURE_PROMPT.
  3. Parse the DECISION line from the LLM output:
       DECISION: RETRY   → retry same step (max 2x per step).
       DECISION: SKIP    → skip step, continue to next.
       DECISION: ABORT   → abort entire plan, emit ERROR.

Retry / skip / abort semantics:
  - Retry: re-run the identical tool call.  Retry counter tracked per step.
    After 2 retries without success the executor automatically ABORTs.
  - Skip: record {status="skipped"} and continue to the next step.
  - Abort: record {status="aborted"} for the failing step, emit an ERROR
    event, and return immediately.  execution_results is partial.

Max iterations: 8.  Enforced by the step count and retry cap together:
  max_steps=6 (spec limit) × max_retries=2 = at most 18 LLM calls, but the
  spec's iteration limit of 8 is interpreted as 8 *LLM calls* (failure
  reasoning calls), not 8 total steps.

Allowed imports: prompts/, models/, mcp/client, config/
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from backend.llm import get_llm_for_agent


from backend.mcp.client import MCPSubprocessError, get_mcp_client
from backend.models.contract.patching import PatchPlan, PatchStep
from backend.models.event import EventType, StatusEvent
from backend.models.state import PatchingSubgraphState
from backend.prompts.patch_executor import PATCH_EXECUTOR_FAILURE_PROMPT

logger = logging.getLogger(__name__)

# Constants

_AGENT_NAME = "patch_executor"
_TEAM = "patching"
_MAX_RETRIES_PER_STEP = 2
_MAX_LLM_CALLS = 8

# Regex for DECISION line from the LLM failure prompt output
_DECISION_RE = re.compile(
    r"DECISION:\s*(RETRY|SKIP|ABORT)\s*[—\-–]?\s*(.*)",
    re.IGNORECASE,
)


# Helpers


def build_context(state: PatchingSubgraphState) -> dict[str, str]:
    """Build a context summary for the patch executor node.

    Extracts the approved PatchPlan and original symptoms to include in
    the executor's AGENT_START event and failure prompt calls.

    Args:
        state: Current patching subgraph state.

    Returns:
        Dict with ``symptoms`` and ``step_list`` keys.
    """
    dr = state.get("diagnosis_result")
    symptoms = dr.diagnosis if dr else "Unknown symptoms."

    plan = state.get("patch_plan")
    if plan:
        lines = []
        for i, step in enumerate(plan.steps):
            lines.append(
                f"  Step {i + 1}: [{step.tool_name}] {step.description} "
                f"— params: {json.dumps(step.params)}"
            )
        step_list = "\n".join(lines)
    else:
        step_list = "No steps."

    return {"symptoms": symptoms, "step_list": step_list}


def _make_event(
    event_type: EventType,
    message: str,
    payload: dict[str, Any] | None = None,
) -> StatusEvent:
    """Construct a StatusEvent for the Patch Executor.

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


def _get_llm() -> ChatGroq:
    """Instantiate the Gemini 2.0 Flash LLM for failure reasoning.

    Returns:
        Configured ``ChatGroq`` instance with low temperature
        for deterministic decision output.
    """
    return get_llm_for_agent("patch_executor")


def _parse_decision(text: str) -> tuple[str, str]:
    """Extract the DECISION directive from LLM failure reasoning output.

    Searches for a line matching ``DECISION: RETRY|SKIP|ABORT — <reason>``.

    Args:
        text: Raw LLM response from the failure prompt.

    Returns:
        Tuple of (decision, reason) where decision is one of RETRY, SKIP,
        ABORT (uppercase), and reason is a short explanation string.
        Defaults to ("ABORT", "Could not parse LLM decision.") on failure.
    """
    match = _DECISION_RE.search(text)
    if match:
        decision = match.group(1).upper()
        reason = match.group(2).strip()
        return decision, reason
    logger.warning("Patch Executor: could not parse DECISION line from LLM output.")
    return "ABORT", "Could not parse LLM decision — aborting for safety."


def _summarise_remaining_steps(
    steps: list[PatchStep],
    current_index: int,
) -> str:
    """Build a short description of steps after the current index.

    Used in the failure prompt to tell the LLM what follow-on steps exist.

    Args:
        steps: Full list of PatchStep objects in the plan.
        current_index: Zero-based index of the step that just failed.

    Returns:
        Human-readable list of remaining steps, or ``"None."`` when this
        is the last step.
    """
    remaining = steps[current_index + 1 :]
    if not remaining:
        return "None."
    parts = []
    for i, step in enumerate(remaining):
        parts.append(
            f"  {i + 1}. [{step.tool_name}] {step.description[:80]}"
        )
    return "\n".join(parts)


# Node function


async def patch_executor_node(state: PatchingSubgraphState) -> dict:
    """Execute the approved PatchPlan step-by-step via MCP write tools.

    Iterates each PatchStep in order.  On success, records the result and
    moves to the next step.  On failure, invokes the LLM to decide whether
    to retry, skip, or abort.

    Emits AGENT_START, TOOL_CALL + TOOL_RESULT per step (normal path),
    AGENT_THINKING + TOOL_CALL + TOOL_RESULT on retry, ERROR on abort,
    AGENT_COMPLETE when all steps finish.

    Args:
        state: Current patching subgraph state.  Must contain ``patch_plan``
            (populated by patch_supervisor_plan or patch_supervisor_revise).

    Returns:
        Partial state update with ``execution_results`` and ``events``.
    """
    events: list[StatusEvent] = list(state.get("events") or [])
    execution_results: list[dict] = []

    ctx = build_context(state)
    plan: PatchPlan | None = state.get("patch_plan")

    if plan is None or not plan.steps:
        events.append(
            _make_event(
                EventType.ERROR,
                "Patch Executor: no patch plan available — aborting.",
                {"reason": "patch_plan is None or has no steps"},
            )
        )
        logger.error("Patch Executor: patch_plan missing from state.")
        return {"execution_results": execution_results, "events": events}

    events.append(
        _make_event(
            EventType.AGENT_START,
            f"Patch Executor: executing {len(plan.steps)} step(s).",
            {"step_count": len(plan.steps), "step_list": ctx["step_list"]},
        )
    )

    mcp = get_mcp_client()
    llm = _get_llm()
    total_steps = len(plan.steps)
    llm_call_count = 0
    aborted = False

    for step_index, step in enumerate(plan.steps):
        retry_count = 0

        while True:  # retry loop for this step
            # Emit TOOL_CALL
            events.append(
                _make_event(
                    EventType.TOOL_CALL,
                    f"Step {step_index + 1}/{total_steps}: {step.tool_name} — {step.description[:80]}",
                    {
                        "step_index": step_index + 1,
                        "tool": step.tool_name,
                        "params": step.params,
                        "retry_count": retry_count,
                    },
                )
            )

            # Execute MCP write tool
            error_message: str | None = None
            result: dict = {}

            try:
                result = await mcp.call_tool(step.tool_name, step.params)
                # An MCPError dict (not an exception) has error=True
                if result.get("error"):
                    error_message = (
                        f"{result.get('code', 'ERROR')}: {result.get('message', 'Unknown error')}"
                    )
            except MCPSubprocessError as exc:
                error_message = str(exc)

            # Success path
            if error_message is None:
                result_preview = json.dumps(result)[:400]
                events.append(
                    _make_event(
                        EventType.TOOL_RESULT,
                        f"Step {step_index + 1} succeeded: {step.tool_name}",
                        {
                            "step_index": step_index + 1,
                            "tool": step.tool_name,
                            "status": "success",
                            "result_preview": result_preview,
                        },
                    )
                )
                execution_results.append(
                    {
                        "step_index": step_index + 1,
                        "tool_name": step.tool_name,
                        "status": "success",
                        "detail": result_preview,
                    }
                )
                logger.debug(
                    "Patch Executor: step %d/%d succeeded (%s).",
                    step_index + 1,
                    total_steps,
                    step.tool_name,
                )
                break  # move to next step

            # Failure path — invoke LLM to decide recovery
            logger.warning(
                "Patch Executor: step %d failed (retry=%d): %s",
                step_index + 1,
                retry_count,
                error_message,
            )

            events.append(
                _make_event(
                    EventType.TOOL_RESULT,
                    f"Step {step_index + 1} FAILED: {error_message[:120]}",
                    {
                        "step_index": step_index + 1,
                        "tool": step.tool_name,
                        "status": "failed",
                        "error": error_message,
                        "retry_count": retry_count,
                    },
                )
            )

            # Enforce hard LLM call cap
            if llm_call_count >= _MAX_LLM_CALLS:
                logger.error(
                    "Patch Executor: LLM call cap (%d) reached — aborting.",
                    _MAX_LLM_CALLS,
                )
                events.append(
                    _make_event(
                        EventType.ERROR,
                        f"Patch Executor: LLM call limit reached — aborting on step {step_index + 1}.",
                        {"step_index": step_index + 1, "llm_calls": llm_call_count},
                    )
                )
                execution_results.append(
                    {
                        "step_index": step_index + 1,
                        "tool_name": step.tool_name,
                        "status": "aborted",
                        "detail": "LLM call cap reached.",
                    }
                )
                aborted = True
                break

            # Call LLM for failure reasoning
            remaining_summary = _summarise_remaining_steps(plan.steps, step_index)
            failure_msgs = PATCH_EXECUTOR_FAILURE_PROMPT.format_messages(
                step_index=step_index + 1,
                total_steps=total_steps,
                tool_name=step.tool_name,
                params=json.dumps(step.params, indent=2),
                description=step.description,
                error_message=error_message,
                retry_count=retry_count,
                remaining_steps_summary=remaining_summary,
            )
            llm_response = await llm.ainvoke(failure_msgs)
            llm_call_count += 1
            reasoning_text: str = llm_response.content or ""

            decision, reason = _parse_decision(reasoning_text)

            events.append(
                _make_event(
                    EventType.AGENT_THINKING,
                    f"Step {step_index + 1} failure reasoning: {decision} — {reason[:120]}",
                    {
                        "step_index": step_index + 1,
                        "decision": decision,
                        "reason": reason,
                        "full_reasoning": reasoning_text[:600],
                    },
                )
            )

            if decision == "RETRY" and retry_count < _MAX_RETRIES_PER_STEP:
                retry_count += 1
                logger.info(
                    "Patch Executor: retrying step %d (attempt %d/%d).",
                    step_index + 1,
                    retry_count,
                    _MAX_RETRIES_PER_STEP,
                )
                continue  # re-enter while loop with same step

            elif decision == "SKIP" or (decision == "RETRY" and retry_count >= _MAX_RETRIES_PER_STEP):
                if decision == "RETRY":
                    reason = f"Max retries ({_MAX_RETRIES_PER_STEP}) exhausted — forced skip."
                events.append(
                    _make_event(
                        EventType.AGENT_THINKING,
                        f"Step {step_index + 1} skipped: {reason[:120]}",
                        {"step_index": step_index + 1, "skip_reason": reason},
                    )
                )
                execution_results.append(
                    {
                        "step_index": step_index + 1,
                        "tool_name": step.tool_name,
                        "status": "skipped",
                        "detail": reason,
                    }
                )
                logger.info("Patch Executor: step %d skipped: %s", step_index + 1, reason)
                break  # move to next step

            else:  # ABORT
                events.append(
                    _make_event(
                        EventType.ERROR,
                        f"Patch Executor: aborting plan at step {step_index + 1} — {reason[:120]}",
                        {
                            "step_index": step_index + 1,
                            "abort_reason": reason,
                            "tool": step.tool_name,
                        },
                    )
                )
                execution_results.append(
                    {
                        "step_index": step_index + 1,
                        "tool_name": step.tool_name,
                        "status": "aborted",
                        "detail": reason,
                    }
                )
                logger.error(
                    "Patch Executor: plan aborted at step %d: %s", step_index + 1, reason
                )
                aborted = True
                break  # exit while loop

        if aborted:
            break  # exit step iteration loop

    # Emit completion event
    success_count = sum(1 for r in execution_results if r.get("status") == "success")
    skipped_count = sum(1 for r in execution_results if r.get("status") == "skipped")
    failed_count = sum(
        1 for r in execution_results if r.get("status") in ("aborted", "failed")
    )

    if aborted:
        summary = (
            f"Execution aborted. "
            f"Completed: {success_count}, skipped: {skipped_count}, aborted: {failed_count}."
        )
    else:
        summary = (
            f"Execution complete. "
            f"Success: {success_count}/{total_steps}, skipped: {skipped_count}."
        )

    events.append(
        _make_event(
            EventType.AGENT_COMPLETE,
            f"Patch Executor: {summary}",
            {
                "success_count": success_count,
                "skipped_count": skipped_count,
                "failed_count": failed_count,
                "aborted": aborted,
                "total_steps": total_steps,
            },
        )
    )

    logger.info("Patch Executor completed: %s", summary)

    return {"execution_results": execution_results, "events": events}
