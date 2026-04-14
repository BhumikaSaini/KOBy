"""Orchestrator agent package.

Exposes the compiled top-level Orchestrator graph and its builder function
so the FastAPI layer (step 11) can import and run the full KOBy pipeline.

The Orchestrator is the only graph compiled with a ``MemorySaver``
checkpointer — this is required so the ``interrupt()`` inside the nested
Patching subgraph can be checkpointed and resumed.

Usage::

    from backend.agents.orchestrator import build_orchestrator_graph

    graph = build_orchestrator_graph()
    config = {"configurable": {"thread_id": session_id}}

    # Start a run
    async for event in graph.astream_events(initial_state, config, version="v2"):
        ...

    # Resume after HITL gate
    graph.update_state(config, {"hitl_decision": "approved"}, as_node="hitl_gate")
    async for event in graph.astream_events(None, config, version="v2"):
        ...
"""

from backend.agents.orchestrator.graph import build_orchestrator_graph

__all__ = ["build_orchestrator_graph"]
