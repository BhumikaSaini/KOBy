"""Orchestrator nodes — non-LLM nodes.

Contains the four deterministic (no-LLM) Orchestrator nodes:
  receive_trigger, create_todo, prepare_retry_context, cannot_diagnose.

The two LLM-dependent nodes (check_diagnosis_quality,
update_todo_and_summarize) live in ``nodes_llm.py``.

Shared helpers and constants (_RETRY_GAPS_MARKER, _make_event,
_write_todos, _ensure_todo_dir) are in ``nodes_helpers.py`` to avoid
circular imports between this module and ``nodes_llm.py``.

Split rationale: combined 6-node file exceeded 500 lines. Nodes split
by LLM dependency; shared helpers extracted to a third file.

Allowed imports: agents/orchestrator/nodes_helpers, prompts/, models/, config/
"""

from __future__ import annotations

import json
import logging
import os

from backend.agents.orchestrator.nodes_helpers import (
    _RETRY_GAPS_MARKER,
    _ensure_todo_dir,
    _make_event,
    _write_todos,
)
from backend.config.settings import get_settings
from backend.models.contract.shared import TodoItem
from backend.models.event import EventType, StatusEvent
from backend.models.state import OrchestratorState

logger = logging.getLogger(__name__)


# Node 1 — receive_trigger


async def receive_trigger_node(state: OrchestratorState) -> dict:
    """Normalise API input and reset per-session artefacts.

    Deletes any stale TODO file for this ``session_id``, computes the TODO
    file path, and emits an AGENT_START event.  Resolves the open item:
    "TODO file cleanup — delete/reset at receive_trigger time".

    Args:
        state: Incoming OrchestratorState populated by the API layer.

    Returns:
        Partial state update: ``todo_file_path``, ``diagnosis_retries``,
        ``current_phase``, ``failure_reason``, ``events``.
    """
    _node = "receive_trigger"
    settings = get_settings()
    events: list[StatusEvent] = list(state.get("events") or [])

    session_id: str = state["session_id"]
    todo_dir: str = settings.todo_storage_path
    _ensure_todo_dir(todo_dir)

    todo_file_path = os.path.join(todo_dir, f"{session_id}.json")
    if os.path.exists(todo_file_path):
        try:
            os.remove(todo_file_path)
            logger.debug("receive_trigger: removed stale TODO file %s.", todo_file_path)
        except OSError as exc:
            logger.warning("receive_trigger: could not remove stale file: %s.", exc)

    events.append(
        _make_event(
            _node,
            EventType.AGENT_START,
            f"Session {session_id} started. Symptoms: {state['symptoms'][:120]}",
            {"session_id": session_id},
        )
    )
    logger.info(
        "receive_trigger: session=%s, symptoms=%d chars.",
        session_id,
        len(state["symptoms"]),
    )
    return {
        "todo_file_path": todo_file_path,
        "diagnosis_retries": 0,
        "current_phase": "diagnosing",
        "failure_reason": None,
        "events": events,
    }


# Node 2 — create_todo


async def create_todo_node(state: OrchestratorState) -> dict:
    """Write the per-session TODO list to the filesystem.

    Creates four standard items covering: diagnosis, patch planning + HITL
    approval, patch execution, and validation.

    Args:
        state: OrchestratorState with ``session_id`` and ``todo_file_path``.

    Returns:
        Partial state update: ``todo_items``, ``events``.
    """
    _node = "create_todo"
    events: list[StatusEvent] = list(state.get("events") or [])

    todo_items: list[TodoItem] = [
        TodoItem(
            id="todo-1",
            description="Diagnose the cluster issue: identify root cause and evidence.",
            status="pending",
            assigned_to="diagnosis_team",
        ),
        TodoItem(
            id="todo-2",
            description="Plan remediation: generate patch plan and obtain HITL approval.",
            status="pending",
            assigned_to="patching_team",
        ),
        TodoItem(
            id="todo-3",
            description="Execute the approved patch steps against the cluster.",
            status="pending",
            assigned_to="patching_team",
        ),
        TodoItem(
            id="todo-4",
            description="Validate the fix: confirm original symptoms are resolved.",
            status="pending",
            assigned_to="patching_team",
        ),
    ]

    file_path = state["todo_file_path"]
    try:
        _write_todos(file_path, todo_items)
        logger.info("create_todo: wrote %d items to %s.", len(todo_items), file_path)
    except OSError as exc:
        logger.error("create_todo: failed to write TODO file: %s.", exc)

    events.append(
        _make_event(
            _node,
            EventType.AGENT_COMPLETE,
            f"Created {len(todo_items)} TODO items.",
            {"todo_count": len(todo_items), "todo_file": file_path},
        )
    )
    return {"todo_items": todo_items, "events": events}


# Node 4 — prepare_retry_context


async def prepare_retry_context_node(state: OrchestratorState) -> dict:
    """Prepare state for a Diagnosis subgraph retry.

    Increments ``diagnosis_retries`` and emits an AGENT_THINKING event
    listing the gaps.  The gaps remain in ``failure_reason`` (prefixed by
    ``_RETRY_GAPS_MARKER``) for ``_diagnosis_subgraph_node`` in graph.py
    to consume when building the next run's ``retry_context``.

    Args:
        state: OrchestratorState; ``failure_reason`` must contain the
            prefixed gaps string from ``check_diagnosis_quality``.

    Returns:
        Partial state update: ``diagnosis_retries``, ``events``.
    """
    _node = "prepare_retry_context"
    events: list[StatusEvent] = list(state.get("events") or [])

    retries = state.get("diagnosis_retries", 0)
    new_retries = retries + 1

    failure_raw = state.get("failure_reason") or ""
    gaps: list[str] = []
    if failure_raw.startswith(_RETRY_GAPS_MARKER):
        try:
            gaps = json.loads(failure_raw[len(_RETRY_GAPS_MARKER):])
        except json.JSONDecodeError:
            gaps = ["Could not parse gap details."]

    gap_summary = "; ".join(gaps[:3]) + ("…" if len(gaps) > 3 else "")
    events.append(
        _make_event(
            _node,
            EventType.AGENT_THINKING,
            (
                f"Diagnosis attempt {retries + 1} failed. "
                f"Retrying (attempt {new_retries + 1} of 3). "
                f"Gaps: {gap_summary or 'see diagnosis result'}."
            ),
            {"retry_number": new_retries, "gaps": gaps},
        )
    )
    logger.info("prepare_retry_context: retry %d, %d gaps.", new_retries, len(gaps))
    return {"diagnosis_retries": new_retries, "events": events}


# Node 5 — cannot_diagnose


async def cannot_diagnose_node(state: OrchestratorState) -> dict:
    """Terminal failure node — surface diagnosis failure to the user.

    Emits an ERROR event with accumulated gaps, sets
    ``current_phase="failed"``, and marks all todo items as failed.

    Args:
        state: OrchestratorState after exhausting all diagnosis retries.

    Returns:
        Partial state update: ``current_phase``, ``failure_reason``,
        ``todo_items`` (all failed), ``events``.
    """
    _node = "cannot_diagnose"
    events: list[StatusEvent] = list(state.get("events") or [])

    failure_raw = state.get("failure_reason") or ""
    gaps: list[str] = []
    if failure_raw.startswith(_RETRY_GAPS_MARKER):
        try:
            gaps = json.loads(failure_raw[len(_RETRY_GAPS_MARKER):])
        except json.JSONDecodeError:
            pass

    dr = state.get("diagnosis_result")
    if dr:
        for g in dr.gaps:
            if g not in gaps:
                gaps.append(g)
        if dr.quality_assessment:
            for g in dr.quality_assessment.gaps:
                if g not in gaps:
                    gaps.append(g)

    retries = state.get("diagnosis_retries", 0)
    failure_reason = (
        f"Could not produce an actionable diagnosis after {retries + 1} attempt(s). "
        f"Unresolved gaps: {'; '.join(gaps) if gaps else 'see diagnosis result'}."
    )
    events.append(
        _make_event(
            _node,
            EventType.ERROR,
            failure_reason,
            {"gaps": gaps, "retries_exhausted": retries},
        )
    )
    logger.error("cannot_diagnose: %s", failure_reason)

    raw_items = list(state.get("todo_items") or [])
    updated_items = [
        TodoItem(
            id=item.id,
            description=item.description,
            status="failed",
            assigned_to=item.assigned_to,
            result="Session failed: could not diagnose the cluster issue.",
        )
        for item in raw_items
    ]

    file_path = state.get("todo_file_path", "")
    if file_path:
        try:
            _write_todos(file_path, updated_items)
        except OSError as exc:
            logger.warning("cannot_diagnose: could not update TODO file: %s.", exc)

    return {
        "current_phase": "failed",
        "failure_reason": failure_reason,
        "todo_items": updated_items,
        "events": events,
    }
