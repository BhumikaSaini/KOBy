"""Patching team subgraph — graph assembly and compilation.

Builds and compiles a LangGraph ``StateGraph(PatchingSubgraphState)`` with
the following topology::

    patch_supervisor_plan
          │
       hitl_gate  ◄─── LangGraph interrupt() — suspends here for HITL
          │
    ┌─────┼──────────────┐
    │     │              │
"approved" │           "rejected"
    │  "edited"          │
    │     │              │
    │  patch_supervisor  │
    │  _revise           │
    │     │              │
    └─────┘             END
          │
     patch_executor
          │
    patch_validator
          │
    patch_supervisor_evaluate
          │
         END

Conditional routing at ``hitl_gate``:
  "approved"  → patch_executor     (plan accepted as-is)
  "edited"    → patch_supervisor_revise → patch_executor
  "rejected"  → END                (validation_result already set as rejected)

The compiled graph is intended to be invoked as a single node from the
Orchestrator graph.  The Orchestrator's graph must be compiled with a
``MemorySaver`` checkpointer so that the ``interrupt()`` in ``hitl_gate``
can be checkpointed and later resumed.

Allowed imports: agents/patching_team/, models/, config/
"""

from __future__ import annotations

import logging
from typing import Literal

from langgraph.graph import END, StateGraph

from backend.agents.patching_team.hitl import hitl_gate_node
from backend.agents.patching_team.patch_executor import patch_executor_node
from backend.agents.patching_team.patch_supervisor import (
    patch_supervisor_evaluate_node,
    patch_supervisor_plan_node,
    patch_supervisor_revise_node,
)
from backend.agents.patching_team.patch_validator import patch_validator_node
from backend.models.state import PatchingSubgraphState

logger = logging.getLogger(__name__)

# Node name constants

_N_PLAN = "patch_supervisor_plan"
_N_HITL = "hitl_gate"
_N_REVISE = "patch_supervisor_revise"
_N_EXECUTOR = "patch_executor"
_N_VALIDATOR = "patch_validator"
_N_EVALUATE = "patch_supervisor_evaluate"


# Conditional edge function


def _route_hitl_gate(
    state: PatchingSubgraphState,
) -> Literal["patch_executor", "patch_supervisor_revise", "__end__"]:
    """Route after the HITL gate node based on the operator's decision.

    This function fires on the SECOND execution of ``hitl_gate`` (after the
    graph is resumed from a ``LangGraph interrupt``).  At that point
    ``hitl_decision`` has been written to state via ``graph.update_state()``.

    Args:
        state: Current patching subgraph state.  ``hitl_decision`` must be
            populated by the time this function runs.

    Returns:
        Node name for the next step, or ``END`` when the plan was rejected.
    """
    decision = state.get("hitl_decision")
    if decision == "approved":
        logger.debug("HITL gate: approved → patch_executor.")
        return _N_EXECUTOR
    elif decision == "edited":
        logger.debug("HITL gate: edited → patch_supervisor_revise.")
        return _N_REVISE
    else:
        # "rejected" or any unexpected value
        logger.info("HITL gate: rejected → END.")
        return END


# Graph builder


def build_patching_graph() -> StateGraph:
    """Build and compile the Patching team subgraph.

    Assembles the ``StateGraph(PatchingSubgraphState)`` with all six nodes
    and edges as specified in the topology diagram above.

    The subgraph is compiled WITHOUT a checkpointer.  The parent Orchestrator
    graph supplies a ``MemorySaver`` so that the ``interrupt()`` in
    ``hitl_gate`` can be checkpointed and resumed.

    Returns:
        Compiled LangGraph ``CompiledStateGraph`` ready for ``ainvoke`` or
        ``astream_events`` from the Orchestrator node.
    """
    graph = StateGraph(PatchingSubgraphState)

    # Register nodes
    graph.add_node(_N_PLAN, patch_supervisor_plan_node)
    graph.add_node(_N_HITL, hitl_gate_node)
    graph.add_node(_N_REVISE, patch_supervisor_revise_node)
    graph.add_node(_N_EXECUTOR, patch_executor_node)
    graph.add_node(_N_VALIDATOR, patch_validator_node)
    graph.add_node(_N_EVALUATE, patch_supervisor_evaluate_node)

    # Entry point
    graph.set_entry_point(_N_PLAN)

    # Linear edges
    graph.add_edge(_N_PLAN, _N_HITL)
    graph.add_edge(_N_REVISE, _N_EXECUTOR)
    graph.add_edge(_N_EXECUTOR, _N_VALIDATOR)
    graph.add_edge(_N_VALIDATOR, _N_EVALUATE)
    graph.add_edge(_N_EVALUATE, END)

    # Conditional edge — hitl_gate decision
    graph.add_conditional_edges(
        _N_HITL,
        _route_hitl_gate,
        {
            _N_EXECUTOR: _N_EXECUTOR,
            _N_REVISE: _N_REVISE,
            END: END,
        },
    )

    return graph.compile()
