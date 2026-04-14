"""Orchestrator graph — top-level KOBy LangGraph graph.

Builds and compiles a ``StateGraph(OrchestratorState)`` with the following
topology::

                   ┌─────────────────────┐
                   │   receive_trigger   │
                   └──────────┬──────────┘
                              │
                   ┌──────────▼──────────┐
                   │    create_todo      │
                   └──────────┬──────────┘
                              │
                   ┌──────────▼──────────┐
                   │  diagnosis_subgraph │  (wrapper around compiled subgraph)
                   └──────────┬──────────┘
                              │
                   ┌──────────▼──────────┐
                   │ check_diagnosis_    │
                   │ quality             │
                   └──────────┬──────────┘
                              │
         ┌────────────────────┼────────────────────┐
         │                    │                    │
    passed=True       passed=False           passed=False
         │             retries < 2            retries >= 2
         │                    │                    │
         │       ┌────────────▼──────────┐         │
         │       │  prepare_retry_       │         │
         │       │  context              │         │
         │       └────────────┬──────────┘         │
         │                    │                    ▼
         │           back to diagnosis_    ┌──────────────────┐
         │              subgraph           │  cannot_diagnose │
         │                                 └────────┬─────────┘
         ▼                                          │ END
┌────────────────────┐
│  patching_subgraph │  (compiled subgraph added directly — owns interrupt)
└────────┬───────────┘
         │
┌────────▼───────────┐
│  update_todo_      │
│  and_summarize     │
└────────┬───────────┘
         │ END

Conditional edge after ``check_diagnosis_quality``:
  passed=True                 → patching_subgraph
  passed=False, retries < 2   → prepare_retry_context → diagnosis_subgraph
  passed=False, retries >= 2  → cannot_diagnose → END

Subgraph integration:

  diagnosis_subgraph:
    Added as an async wrapper node (``_diagnosis_subgraph_node``) that
    explicitly maps state between OrchestratorState and
    DiagnosisSubgraphState.  A wrapper is used here (rather than adding
    the compiled graph directly) because DiagnosisSubgraphState has a
    ``retry_context`` field that does not exist in OrchestratorState.
    The wrapper derives this field from the previous failed
    ``diagnosis_result`` on retry runs.

  patching_subgraph:
    Added as the compiled graph object directly (no wrapper).  This is
    required so LangGraph's MemorySaver checkpointer can snapshot the
    nested PatchingSubgraphState at the ``interrupt()`` point inside
    ``hitl_gate``.  If a wrapper were used instead, the ``GraphInterrupt``
    exception would prevent the wrapper from returning, and the parent
    graph would have no snapshot of the patching subgraph's internal state
    (specifically ``patch_plan``) to resume from correctly.

    State bridging for patching is handled automatically by LangGraph for
    the shared keys: ``diagnosis_result``, ``patch_plan``,
    ``validation_result``, and ``events``.  Keys present only in
    PatchingSubgraphState (``hitl_decision``, ``user_edits``,
    ``execution_results``, ``quality_assessment``) start from their
    TypedDict defaults within the subgraph.

    On resume from HITL, the API layer (step 11) must call::

        graph.update_state(
            config,
            {"hitl_decision": decision, "user_edits": edits},
            as_node="hitl_gate",
        )

    where ``config`` includes the correct ``checkpoint_ns`` for the
    patching subgraph.

Spec gaps recorded in BUILD_TRACKER.md:
  - OrchestratorState has no ``retry_context`` field.  Resolved via the
    wrapper approach and failure_reason transient carrier (see nodes.py).
  - OrchestratorState has no ``hitl_decision`` / ``user_edits`` fields.
    Resolved by using direct compiled subgraph for patching.

Allowed imports: agents/diagnosis_team, agents/patching_team,
                 agents/orchestrator/nodes, models/, config/
"""

from __future__ import annotations

import logging
from typing import Literal

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from backend.agents.diagnosis_team import build_diagnosis_graph
from backend.agents.orchestrator.nodes import (
    cannot_diagnose_node,
    create_todo_node,
    prepare_retry_context_node,
    receive_trigger_node,
)
from backend.agents.orchestrator.nodes_helpers import _RETRY_GAPS_MARKER
from backend.agents.orchestrator.nodes_llm import (
    check_diagnosis_quality_node,
    update_todo_and_summarize_node,
)
from backend.agents.patching_team import build_patching_graph
from backend.models.state import DiagnosisSubgraphState, OrchestratorState

logger = logging.getLogger(__name__)

# Node name constants

_N_RECEIVE = "receive_trigger"
_N_CREATE_TODO = "create_todo"
_N_DIAGNOSIS = "diagnosis_subgraph"
_N_QUALITY = "check_diagnosis_quality"
_N_RETRY = "prepare_retry_context"
_N_CANNOT = "cannot_diagnose"
_N_PATCHING = "patching_subgraph"
_N_SUMMARIZE = "update_todo_and_summarize"

# Subgraph compilation (module-level singletons)

# Compiled once; reused for all runs on this process.
_diagnosis_compiled = build_diagnosis_graph()
_patching_compiled = build_patching_graph()


# Diagnosis subgraph wrapper


async def _diagnosis_subgraph_node(state: OrchestratorState) -> dict:
    """State-bridging wrapper that invokes the Diagnosis compiled subgraph.

    Constructs a ``DiagnosisSubgraphState`` from the current
    ``OrchestratorState``, invoking the compiled diagnosis graph, and
    merges the result back.

    On the first diagnosis attempt ``retry_context`` is empty.  On retries,
    it is computed from the previous ``DiagnosisResult`` gaps plus the
    Orchestrator-level gaps stored transiently in ``failure_reason`` by
    ``check_diagnosis_quality``.

    The subgraph is started with a fresh ``events`` list; the parent's
    accumulated events are prepended manually in the return value so the
    full timeline is preserved in OrchestratorState.

    Args:
        state: Current OrchestratorState.

    Returns:
        Partial state update dict with ``diagnosis_result`` and ``events``.
    """
    retries: int = state.get("diagnosis_retries", 0)

    # Build retry_context from previous failed run (if this is a retry).
    retry_context: list[str] = []
    if retries > 0:
        # Gaps captured by check_diagnosis_quality in failure_reason.
        failure_raw = state.get("failure_reason") or ""
        if failure_raw.startswith(_RETRY_GAPS_MARKER):
            import json as _json
            try:
                retry_context = _json.loads(failure_raw[len(_RETRY_GAPS_MARKER):])
            except ValueError:
                pass

        # Supplement with gaps embedded in the last DiagnosisResult.
        dr = state.get("diagnosis_result")
        if dr:
            for g in dr.gaps:
                if g not in retry_context:
                    retry_context.append(g)
            if dr.quality_assessment:
                for g in dr.quality_assessment.gaps:
                    if g not in retry_context:
                        retry_context.append(g)

    logger.info(
        "_diagnosis_subgraph_node: attempt %d, retry_context=%d gaps.",
        retries + 1,
        len(retry_context),
    )

    # Build the subgraph-specific initial state (fresh per run).
    sub_input: DiagnosisSubgraphState = {  # type: ignore[typeddict-item]
        "session_id": state["session_id"],
        "symptoms": state["symptoms"],
        "retry_context": retry_context,
        "cluster_snapshot": None,
        "diagnosis_strategy": None,
        "rag_results": None,
        "rag_confidence": None,
        "web_search_results": None,
        "diagnosis_result": None,
        "quality_assessment": None,
        "events": [],  # Start fresh; merged with parent events below.
    }

    result: DiagnosisSubgraphState = await _diagnosis_compiled.ainvoke(sub_input)

    # Merge events: parent events (receive_trigger, create_todo) come first.
    parent_events = list(state.get("events") or [])
    sub_events = list(result.get("events") or [])

    return {
        "diagnosis_result": result.get("diagnosis_result"),
        "events": parent_events + sub_events,
    }


# Conditional routing edge


def _route_after_quality_check(
    state: OrchestratorState,
) -> Literal[
    "patching_subgraph",
    "prepare_retry_context",
    "cannot_diagnose",
]:
    """Route after check_diagnosis_quality based on outcome and retry count.

    Reads the ``failure_reason`` sentinel written by ``check_diagnosis_quality``
    to determine whether the quality gate passed.  When the reason starts with
    the ``_RETRY_GAPS_MARKER`` prefix, the gate failed.

    Args:
        state: Current OrchestratorState after ``check_diagnosis_quality``.

    Returns:
        Node name for the next step in the graph.
    """
    failure_raw = state.get("failure_reason") or ""
    passed = not failure_raw.startswith(_RETRY_GAPS_MARKER)

    if passed:
        logger.debug("_route_after_quality_check: passed → %s.", _N_PATCHING)
        return _N_PATCHING

    retries = state.get("diagnosis_retries", 0)
    if retries < 2:
        logger.info(
            "_route_after_quality_check: failed, retries=%d < 2 → %s.",
            retries,
            _N_RETRY,
        )
        return _N_RETRY

    logger.warning(
        "_route_after_quality_check: failed, retries=%d >= 2 → %s.",
        retries,
        _N_CANNOT,
    )
    return _N_CANNOT


# Graph builder


def build_orchestrator_graph() -> object:
    """Build and compile the top-level Orchestrator graph with MemorySaver.

    Assembles the ``StateGraph(OrchestratorState)`` with all nodes and
    edges as specified in the module topology diagram.  Compiles with
    a ``MemorySaver`` checkpointer so that the ``interrupt()`` inside
    the nested Patching subgraph can be checkpointed and resumed.

    The diagnosis subgraph is added as an async wrapper node so that
    ``retry_context`` can be injected from ``OrchestratorState`` fields.

    The patching subgraph is added as the compiled graph object directly
    to preserve LangGraph's ability to checkpoint through ``interrupt()``.

    Returns:
        Compiled ``CompiledStateGraph`` ready for ``astream_events`` and
        ``update_state`` / resume calls.
    """
    graph = StateGraph(OrchestratorState)

    # Register nodes
    graph.add_node(_N_RECEIVE, receive_trigger_node)
    graph.add_node(_N_CREATE_TODO, create_todo_node)
    graph.add_node(_N_DIAGNOSIS, _diagnosis_subgraph_node)
    graph.add_node(_N_QUALITY, check_diagnosis_quality_node)
    graph.add_node(_N_RETRY, prepare_retry_context_node)
    graph.add_node(_N_CANNOT, cannot_diagnose_node)
    graph.add_node(_N_PATCHING, _patching_compiled)
    graph.add_node(_N_SUMMARIZE, update_todo_and_summarize_node)

    # Entry point
    graph.set_entry_point(_N_RECEIVE)

    # Linear edges
    graph.add_edge(_N_RECEIVE, _N_CREATE_TODO)
    graph.add_edge(_N_CREATE_TODO, _N_DIAGNOSIS)
    graph.add_edge(_N_DIAGNOSIS, _N_QUALITY)
    graph.add_edge(_N_RETRY, _N_DIAGNOSIS)
    graph.add_edge(_N_CANNOT, END)
    graph.add_edge(_N_PATCHING, _N_SUMMARIZE)
    graph.add_edge(_N_SUMMARIZE, END)

    # Conditional edge — quality gate
    graph.add_conditional_edges(
        _N_QUALITY,
        _route_after_quality_check,
        {
            _N_PATCHING: _N_PATCHING,
            _N_RETRY: _N_RETRY,
            _N_CANNOT: _N_CANNOT,
        },
    )

    # Compile with MemorySaver — required for HITL interrupt() checkpointing.
    checkpointer = MemorySaver()
    return graph.compile(checkpointer=checkpointer)
