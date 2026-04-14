"""Diagnosis team subgraph — graph assembly and compilation.

Builds and compiles a LangGraph ``StateGraph(DiagnosisSubgraphState)`` with
the following topology::

    cluster_inspector
          │
    diagnosis_supervisor_plan
          │
       rag_agent
          │
    check_rag_confidence ──────────────────────────────────┐
          │  (confidence >= threshold)                      │  (confidence < threshold)
          │                                         web_search_agent
          │                                                 │
          └───────────────────────────────────────────────▶│
                                                           ▼
                                            diagnosis_supervisor_synthesize
                                                           │
                                               self_validate_diagnosis
                                                     │           │
                                               passed=True  passed=False
                                                     │      retries < 1
                                                    END    back to rag_agent

The compiled graph is intended to be invoked as a single node from the
Orchestrator graph.

Allowed imports: agents/diagnosis_team/, models/, config/
"""

from __future__ import annotations

import logging
from typing import Literal

from langgraph.graph import END, StateGraph

from backend.agents.diagnosis_team.cluster_inspector import cluster_inspector_node
from backend.agents.diagnosis_team.rag_agent import rag_agent_node
from backend.agents.diagnosis_team.supervisor import (
    check_rag_confidence_node,
    diagnosis_supervisor_plan_node,
    diagnosis_supervisor_synthesize_node,
    self_validate_diagnosis_node,
)
from backend.agents.diagnosis_team.web_search_agent import web_search_agent_node
from backend.models.event import EventType
from backend.models.state import DiagnosisSubgraphState

logger = logging.getLogger(__name__)

# Node name constants

_N_CLUSTER_INSPECTOR = "cluster_inspector"
_N_PLAN = "diagnosis_supervisor_plan"
_N_RAG = "rag_agent"
_N_CHECK_CONFIDENCE = "check_rag_confidence"
_N_WEB_SEARCH = "web_search_agent"
_N_SYNTHESIZE = "diagnosis_supervisor_synthesize"
_N_SELF_VALIDATE = "self_validate_diagnosis"


# Conditional edge functions


def _route_rag_confidence(
    state: DiagnosisSubgraphState,
) -> Literal["web_search_agent", "diagnosis_supervisor_synthesize"]:
    """Route after the RAG confidence check node.

    Compares ``rag_confidence`` against the threshold from
    ``diagnosis_strategy``.  If confidence is below threshold, the Web
    Search Agent is invoked to supplement KB results.

    Args:
        state: Current diagnosis subgraph state.

    Returns:
        Node name to route to next.
    """
    rag_confidence = state.get("rag_confidence") or 0.0
    strategy = state.get("diagnosis_strategy")
    threshold = strategy.confidence_threshold if strategy else 0.7

    if rag_confidence < threshold:
        logger.debug(
            "RAG confidence %.2f below threshold %.2f — routing to web search.",
            rag_confidence,
            threshold,
        )
        return _N_WEB_SEARCH
    logger.debug(
        "RAG confidence %.2f meets threshold %.2f — skipping web search.",
        rag_confidence,
        threshold,
    )
    return _N_SYNTHESIZE


def _route_after_validation(
    state: DiagnosisSubgraphState,
) -> Literal["rag_agent", "__end__"]:
    """Route after the self-validation node.

    Allows at most one internal retry: if the quality assessment failed and
    this is the first validation attempt (counted via AGENT_START events in
    the events list), route back to ``rag_agent`` for a re-run.  On the
    second failure, route to END so the Orchestrator can decide whether to
    retry the whole subgraph.

    Args:
        state: Current diagnosis subgraph state.

    Returns:
        ``"rag_agent"`` for an internal retry, or ``END`` to terminate.
    """
    qa = state.get("quality_assessment")
    if qa is None or qa.passed:
        return END

    # Count how many times self_validate_diagnosis has already fired by
    # looking at AGENT_START events emitted by that node.
    validation_starts = sum(
        1
        for e in state.get("events", [])
        if e.agent_name == _N_SELF_VALIDATE
        and e.type == EventType.AGENT_START
    )

    if validation_starts <= 1:
        logger.info(
            "Self-validation failed (attempt %d); retrying via rag_agent.",
            validation_starts,
        )
        return _N_RAG

    logger.info(
        "Self-validation failed after %d attempts; terminating subgraph.",
        validation_starts,
    )
    return END


# Graph builder


def build_diagnosis_graph() -> StateGraph:
    """Build and compile the Diagnosis team subgraph.

    Assembles the ``StateGraph(DiagnosisSubgraphState)`` with all nodes and
    edges as specified in the topology diagram.  The compiled graph is
    intended to be called as a single node from the Orchestrator.

    Returns:
        Compiled LangGraph ``StateGraph`` ready for ``ainvoke`` / ``astream``.
    """
    graph = StateGraph(DiagnosisSubgraphState)

    # Register nodes
    graph.add_node(_N_CLUSTER_INSPECTOR, cluster_inspector_node)
    graph.add_node(_N_PLAN, diagnosis_supervisor_plan_node)
    graph.add_node(_N_RAG, rag_agent_node)
    graph.add_node(_N_CHECK_CONFIDENCE, check_rag_confidence_node)
    graph.add_node(_N_WEB_SEARCH, web_search_agent_node)
    graph.add_node(_N_SYNTHESIZE, diagnosis_supervisor_synthesize_node)
    graph.add_node(_N_SELF_VALIDATE, self_validate_diagnosis_node)

    # Entry point
    graph.set_entry_point(_N_CLUSTER_INSPECTOR)

    # Linear edges
    graph.add_edge(_N_CLUSTER_INSPECTOR, _N_PLAN)
    graph.add_edge(_N_PLAN, _N_RAG)
    graph.add_edge(_N_RAG, _N_CHECK_CONFIDENCE)
    graph.add_edge(_N_WEB_SEARCH, _N_SYNTHESIZE)
    graph.add_edge(_N_SYNTHESIZE, _N_SELF_VALIDATE)

    # Conditional edges
    graph.add_conditional_edges(
        _N_CHECK_CONFIDENCE,
        _route_rag_confidence,
        {
            _N_WEB_SEARCH: _N_WEB_SEARCH,
            _N_SYNTHESIZE: _N_SYNTHESIZE,
        },
    )

    graph.add_conditional_edges(
        _N_SELF_VALIDATE,
        _route_after_validation,
        {
            _N_RAG: _N_RAG,
            END: END,
        },
    )

    return graph.compile()
