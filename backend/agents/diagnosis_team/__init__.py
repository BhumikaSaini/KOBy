"""Diagnosis team subgraph package.

Exposes the compiled ``diagnosis_subgraph`` used by the Orchestrator as a
single LangGraph node.  Internal agents and nodes are not re-exported — the
Orchestrator only needs the compiled graph.

Usage::

    from backend.agents.diagnosis_team import build_diagnosis_graph

    graph = build_diagnosis_graph()
    result = await graph.ainvoke(initial_state)
"""

from backend.agents.diagnosis_team.graph import build_diagnosis_graph

__all__ = ["build_diagnosis_graph"]
