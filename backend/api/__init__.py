"""API package — FastAPI routers and process-level session registry.

Re-exports all four routers for mounting in main.py:

    from backend.api import run_router, resume_router, reset_router, scenarios_router

SESSION_REGISTRY is a process-level dict keyed by session_id. Each entry
holds the compiled LangGraph graph and run config so that resume.py can
find the right graph after a HITL interrupt.

Entry schema:
    SESSION_REGISTRY[session_id] = {
        "graph":  <CompiledStateGraph>,
        "config": {"configurable": {"thread_id": session_id}},
    }

No eviction policy — entries accumulate for the process lifetime. Fine for
the single-user demo scope.
"""

from __future__ import annotations

from backend.api.registry import SESSION_REGISTRY
from backend.api.routes.reset import router as reset_router
from backend.api.routes.resume import router as resume_router
from backend.api.routes.run import router as run_router
from backend.api.routes.scenarios import router as scenarios_router

__all__ = [
    "SESSION_REGISTRY",
    "run_router",
    "resume_router",
    "reset_router",
    "scenarios_router",
]
