"""Patching team agents — public interface.

Exports the compiled patching subgraph builder so the Orchestrator can
import a single symbol and invoke the compiled graph as a node.

Usage::

    from backend.agents.patching_team import build_patching_graph
    patching_graph = build_patching_graph()
"""

from backend.agents.patching_team.graph import build_patching_graph

__all__ = ["build_patching_graph"]
