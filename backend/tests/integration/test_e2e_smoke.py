"""End-to-end smoke test: CrashLoopBackOff scenario.

This test exercises the full KOBy agent pipeline — Orchestrator →
Diagnosis team → Patching team (with HITL approval) → Validation —
against the ``crashloopbackoff`` cluster simulation scenario.

What is real vs mocked
----------------------
Real (live API calls):
    - Gemini 2.0 Flash via ``ChatGoogleGenerativeAI`` for all 15 agent LLM
      nodes.

Mocked (in-process):
    - MCP transport — replaced by ``InMemoryMCPClient`` that dispatches
      tool calls directly to ``*_impl`` functions on a
      ``ClusterStateManager`` loaded with ``crashloopbackoff.json``.
    - Pinecone retrieval — ``backend.tools.pinecone_tool.retrieve`` and
      ``compute_confidence`` return pre-canned CrashLoopBackOff chunks.
    - Tavily web search — ``TavilyTool._run``/``_arun`` return ``[]``
      (should not be invoked when RAG confidence ≥ 0.91).

Success assertions
------------------
- ``final_state["current_phase"] == "done"``
- ``final_state["validation_result"].passed is True``
- No ``StatusEvent`` with ``type == EventType.ERROR`` emitted.
- All ``TodoItem`` instances have ``status == "done"``.

HITL handling
-------------
LangGraph's ``interrupt()`` pauses the graph at the HITL gate.  This test
detects the pause via ``graph.aget_state(config).next`` and resumes with
``hitl_decision="approved"`` so the Patch Executor runs without human
interaction.

Runtime
-------
Target: under 60 seconds on a warm Gemini model.
Hard skip: when ``GEMINI_API_KEY`` is not set in the environment.
"""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any

import pytest

from backend.agents.orchestrator.graph import build_orchestrator_graph
from backend.models.event import EventType, StatusEvent
from backend.models.contract.shared import TodoItem
from backend.models.contract.patching import ValidationResult

logger = logging.getLogger(__name__)


pytestmark = pytest.mark.skipif(
    not os.environ.get("GEMINI_API_KEY"),
    reason=(
        "GEMINI_API_KEY is not set. "
        "Export a valid Google AI Studio key to run the integration smoke test."
    ),
)


_SCENARIO: str = "crashloopbackoff"

_SYMPTOMS: str = (
    "The payment-api pods in the production namespace are repeatedly crashing "
    "and restarting. Containers show CrashLoopBackOff status. The deployment "
    "payment-api has 0 available replicas. This started approximately 30 minutes ago."
)



def _collect_error_events(events: list[StatusEvent]) -> list[StatusEvent]:
    """Return only ERROR-typed events from an event list.

    Args:
        events: Full list of events accumulated in ``OrchestratorState``.

    Returns:
        Filtered list containing only ``EventType.ERROR`` events.
    """
    return [e for e in events if e.type == EventType.ERROR]


def _collect_failed_todos(todo_items: list[TodoItem]) -> list[TodoItem]:
    """Return TodoItems that are not in the ``"done"`` state.

    Args:
        todo_items: List from ``OrchestratorState.todo_items``.

    Returns:
        Items whose ``status`` is not ``"done"``.
    """
    return [item for item in todo_items if item.status != "done"]


def _build_initial_input(session_id: str) -> dict[str, Any]:
    """Construct the initial ``OrchestratorState`` dict for ``ainvoke``.

    Sets all required TypedDict keys to their correct initial values.
    The ``receive_trigger`` node overwrites the mutable fields on first
    execution; these values serve as a safe starting baseline.

    Args:
        session_id: Unique session identifier used as the LangGraph
            ``thread_id`` and TODO file prefix.

    Returns:
        Partial ``OrchestratorState`` dict ready to pass to ``ainvoke``.
    """
    return {
        "session_id": session_id,
        "symptoms": _SYMPTOMS,
        "initial_cluster_info": None,
        "todo_file_path": "",
        "todo_items": [],
        "diagnosis_result": None,
        "patch_plan": None,
        "validation_result": None,
        "diagnosis_retries": 0,
        "current_phase": "diagnosing",
        "failure_reason": None,
        "events": [],
    }


@pytest.mark.timeout(180)  # Hard ceiling; target is under 60 s on warm model.
async def test_crashloopbackoff_e2e(
    override_settings: None,
    in_memory_mcp_client: Any,
    mock_rag_pipeline: None,
    mock_tavily_tool: None,
) -> None:
    """Run the full KOBy pipeline for the CrashLoopBackOff scenario.

    This is the primary integration smoke test.  It exercises every agent
    in the hierarchy with real Gemini LLM calls and an in-memory cluster
    state.  The HITL gate is automatically approved so the test is fully
    non-interactive.

    Fixture dependencies (from ``backend/tests/conftest.py``):
        override_settings:      Sets ``TODO_STORAGE_PATH`` and
                                ``CLUSTER_SCENARIOS_PATH`` to test-local
                                paths and clears the settings LRU cache.
        in_memory_mcp_client:   Patches ``get_mcp_client()`` with an
                                ``InMemoryMCPClient`` backed by the
                                crashloopbackoff scenario.
        mock_rag_pipeline:      Pre-canned CrashLoopBackOff RAG chunks
                                with confidence 0.91.
        mock_tavily_tool:       Tavily returns ``[]`` (safety net).

    Args:
        override_settings:    Applied via fixture side-effects.
        in_memory_mcp_client: Injected MCP mock (unused directly by test).
        mock_rag_pipeline:    Applied via fixture side-effects.
        mock_tavily_tool:     Applied via fixture side-effects.

    Assertions:
        - ``current_phase == "done"``
        - ``validation_result.passed is True``
        - Zero ``ERROR`` events in the event stream.
        - All ``TodoItem`` instances have ``status == "done"``.
    """
    session_id: str = f"smoke-{uuid.uuid4().hex[:8]}"
    config: dict[str, Any] = {"configurable": {"thread_id": session_id}}
    initial_input: dict[str, Any] = _build_initial_input(session_id)

    # Build a fresh graph (new MemorySaver checkpointer per run).
    graph = build_orchestrator_graph()

    logger.info(
        "Smoke test starting: session_id=%s scenario=%s",
        session_id,
        _SCENARIO,
    )

    # Phase 1: Run until the HITL interrupt
    # LangGraph's interrupt() suspends ainvoke and returns the state
    # accumulated up to the interrupt point.  The graph is checkpointed
    # in the MemorySaver so it can be resumed later.
    first_result: dict[str, Any] = await graph.ainvoke(initial_input, config)

    logger.info(
        "Phase 1 complete: current_phase=%r diagnosis_result=%s",
        first_result.get("current_phase"),
        "present" if first_result.get("diagnosis_result") else "absent",
    )

    # HITL gate detection
    # If the graph is paused (`.next` is non-empty), inject the approval
    # decision and resume.  If the graph ran to completion without a HITL
    # pause (e.g. if the spec changes to remove the interrupt), we accept
    # the first result directly — the final assertions will catch any issues.
    snapshot = await graph.aget_state(config)
    final_state: dict[str, Any]

    if snapshot.next:
        logger.info(
            "HITL gate detected: graph paused at node(s) %s. "
            "Injecting approved decision.",
            snapshot.next,
        )

        # Inject the operator's approval into the paused checkpoint.
        # as_node="hitl_gate" tells LangGraph to treat these values as
        # if hitl_gate returned them, firing the conditional edge routing.
        await graph.aupdate_state(
            config,
            {"hitl_decision": "approved", "user_edits": None},
            as_node="hitl_gate",
        )

        # Resume from the checkpoint.  Passing input=None resumes from
        # the last checkpointed state rather than starting a new run.
        final_state = await graph.ainvoke(None, config)

        logger.info(
            "Phase 2 (resume) complete: current_phase=%r",
            final_state.get("current_phase"),
        )
    else:
        # Graph ran to completion without interrupting — use first result.
        logger.info(
            "No HITL interrupt detected; using first result as final state."
        )
        final_state = first_result

    _assert_phase_done(final_state, session_id)
    _assert_validation_passed(final_state, session_id)
    _assert_no_error_events(final_state, session_id)
    _assert_all_todos_done(final_state, session_id)

    logger.info(
        "Smoke test PASSED: session_id=%s all assertions satisfied.",
        session_id,
    )


def _assert_phase_done(state: dict[str, Any], session_id: str) -> None:
    """Assert ``current_phase == "done"``.

    Args:
        state: Final ``OrchestratorState`` dict.
        session_id: Used in failure messages for traceability.

    Raises:
        AssertionError: If the phase is not ``"done"``.
    """
    phase: str = state.get("current_phase", "<missing>")
    failure_reason: str | None = state.get("failure_reason")
    assert phase == "done", (
        f"[{session_id}] Expected current_phase='done', got {phase!r}. "
        f"failure_reason={failure_reason!r}. "
        "The orchestrator did not complete successfully — check agent logs "
        "for diagnosis failure or patch rejection."
    )


def _assert_validation_passed(state: dict[str, Any], session_id: str) -> None:
    """Assert ``validation_result`` is present and ``passed is True``.

    Args:
        state: Final ``OrchestratorState`` dict.
        session_id: Used in failure messages for traceability.

    Raises:
        AssertionError: If the validation result is absent or failed.
    """
    validation_result: ValidationResult | None = state.get("validation_result")
    assert validation_result is not None, (
        f"[{session_id}] validation_result is None — patching subgraph did not "
        "complete or the Patch Validator node was skipped."
    )
    assert validation_result.passed is True, (
        f"[{session_id}] ValidationResult.passed is False. "
        f"symptoms_remaining={validation_result.symptoms_remaining!r}. "
        f"evidence={validation_result.evidence!r}"
    )


def _assert_no_error_events(state: dict[str, Any], session_id: str) -> None:
    """Assert that no ``ERROR`` events were emitted during the run.

    Args:
        state: Final ``OrchestratorState`` dict.
        session_id: Used in failure messages for traceability.

    Raises:
        AssertionError: If any ERROR event is present in the event stream.
    """
    events: list[StatusEvent] = list(state.get("events") or [])
    error_events: list[StatusEvent] = _collect_error_events(events)

    assert not error_events, (
        f"[{session_id}] {len(error_events)} ERROR event(s) were emitted:\n"
        + "\n".join(
            f"  [{e.agent_name}] {e.message}" for e in error_events
        )
    )


def _assert_all_todos_done(state: dict[str, Any], session_id: str) -> None:
    """Assert that every ``TodoItem`` in the session has ``status == "done"``.

    Args:
        state: Final ``OrchestratorState`` dict.
        session_id: Used in failure messages for traceability.

    Raises:
        AssertionError: If any TodoItem is not in the ``"done"`` state.
    """
    todo_items: list[TodoItem] = list(state.get("todo_items") or [])

    assert todo_items, (
        f"[{session_id}] todo_items list is empty — the create_todo node "
        "may not have run or its output was not propagated to the final state."
    )

    failed: list[TodoItem] = _collect_failed_todos(todo_items)
    assert not failed, (
        f"[{session_id}] {len(failed)} of {len(todo_items)} TodoItem(s) "
        "did not reach 'done' status:\n"
        + "\n".join(
            f"  id={item.id!r} status={item.status!r} "
            f"assigned_to={item.assigned_to!r} result={item.result!r}"
            for item in failed
        )
    )
