"""Shared pytest fixtures for the KOBy backend test suite.

This conftest.py is discovered by pytest for all tests under
``backend/tests/`` and its subdirectories.

Fixtures provided
-----------------
scenarios_path        Real path to ``cluster_simulation/scenarios/``.
tmp_todo_dir          Temporary directory for per-session TODO JSON files.
override_settings     Overrides pydantic-settings fields for the test run.
in_memory_mcp_client  Patches ``get_mcp_client()`` with an in-memory
                      ``InMemoryMCPClient`` backed by ``ClusterStateManager``
                      — no MCP subprocess spawned.
mock_rag_pipeline     Patches ``backend.tools.pinecone_tool.retrieve`` and
                      ``compute_confidence`` to return realistic
                      CrashLoopBackOff chunks without touching Pinecone.
mock_tavily_tool      Patches ``TavilyTool._arun`` / ``_run`` to return an
                      empty list (web search not required when RAG is
                      high-confidence).

Design notes
------------
- ``PINECONE_API_KEY`` and ``TAVILY_API_KEY`` are set to placeholder
  values at *module load time* (before any settings object is created)
  so that pydantic-settings validation does not fail during test
  collection even when these keys are absent from the environment.
- ``GEMINI_API_KEY`` is **not** set here; the integration smoke test
  requires a real key and skips itself when the variable is absent.
"""

from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

# ---------------------------------------------------------------------------
# Module-level env var injection
# Must happen before any pydantic_settings Settings object is created so
# that validation succeeds during test collection on CI runners that only
# have GEMINI_API_KEY in their secrets.
# ---------------------------------------------------------------------------

os.environ.setdefault("PINECONE_API_KEY", "mock-pinecone-key-for-tests")
os.environ.setdefault("TAVILY_API_KEY", "mock-tavily-key-for-tests")

# Deferred imports so the env vars above are set before settings is read.
from backend.config.settings import get_settings  # noqa: E402
from backend.mcp.client import MCPSubprocessError  # noqa: E402
from backend.mcp.cluster_state import ClusterStateManager  # noqa: E402
from backend.mcp.tools import (  # noqa: E402
    apply_patch_impl,
    describe_node_impl,
    get_cluster_nodes_impl,
    get_configmap_impl,
    get_deployment_impl,
    get_events_impl,
    get_ingress_impl,
    get_pod_logs_impl,
    get_pod_status_impl,
    get_pvc_status_impl,
    get_resource_quota_impl,
    get_service_impl,
    reset_cluster_state_impl,
    restart_pod_impl,
    scale_deployment_impl,
)

logger = logging.getLogger(__name__)

_PROJECT_ROOT: Path = Path(__file__).parent.parent.parent
_SCENARIOS_DIR: Path = _PROJECT_ROOT / "cluster_simulation" / "scenarios"


class InMemoryMCPClient:
    """Drop-in replacement for ``MCPClient`` that calls tool impl functions
    directly against an in-memory ``ClusterStateManager``.

    No subprocess is spawned and no stdio transport is involved.  All tool
    call results are serialised to plain dicts/lists in the same way the
    FastMCP server serialises them, so agents receive the exact same data
    shape they would receive in production.

    Attributes:
        _manager: The ``ClusterStateManager`` whose ``current_state`` is
            passed to every tool implementation function.
    """

    def __init__(self, manager: ClusterStateManager) -> None:
        """Initialise with an already-loaded ``ClusterStateManager``.

        Args:
            manager: State manager with a scenario already loaded.
        """
        self._manager: ClusterStateManager = manager

    async def call_tool(self, name: str, params: dict) -> Any:
        """Route a named tool call to its implementation function.

        Replicates the serialisation the FastMCP server performs before
        writing JSON to the stdio transport:
        - ``MCPError`` → ``model_dump()``
        - ``list[BaseModel]`` → ``[r.model_dump() for r in result]``
        - ``BaseModel`` → ``model_dump()``

        Args:
            name: Exact MCP tool name (e.g. ``"get_pod_status"``).
            params: Tool input parameters dict.

        Returns:
            Serialised tool result — a dict, a list of dicts, or the raw
            value when no Pydantic model is involved.

        Raises:
            MCPSubprocessError: If ``name`` does not match any known tool.
        """
        state: dict = self._manager.current_state
        raw: Any = self._dispatch(name, params, state)
        return _serialise(raw)

    def _dispatch(self, name: str, params: dict, state: dict) -> Any:
        """Map *name* to the correct impl function and call it.

        Args:
            name: MCP tool name.
            params: Raw params dict from the agent.
            state: Live ``current_state`` from the manager.

        Returns:
            Raw return value from the impl function (Pydantic model or list
            of models).

        Raises:
            MCPSubprocessError: For unknown tool names.
        """
        if name == "get_cluster_nodes":
            return get_cluster_nodes_impl(state=state)

        if name == "get_pod_status":
            return get_pod_status_impl(
                namespace=params.get("namespace", "default"),
                pod_name=params.get("pod_name"),
                state=state,
            )

        if name == "get_pod_logs":
            return get_pod_logs_impl(
                namespace=params.get("namespace", "default"),
                pod_name=params["pod_name"],
                container_name=params.get("container_name"),
                tail_lines=int(params.get("tail_lines", 100)),
                state=state,
            )

        if name == "restart_pod":
            return restart_pod_impl(
                namespace=params.get("namespace", "default"),
                pod_name=params["pod_name"],
                state=state,
            )

        if name == "get_events":
            return get_events_impl(
                namespace=params.get("namespace", "default"),
                event_type=params.get("event_type"),
                involved_kind=params.get("involved_kind"),
                involved_name=params.get("involved_name"),
                state=state,
            )

        if name == "describe_node":
            return describe_node_impl(
                node_name=params["node_name"],
                state=state,
            )

        if name == "get_resource_quota":
            return get_resource_quota_impl(
                namespace=params.get("namespace", "default"),
                state=state,
            )

        if name == "get_deployment":
            return get_deployment_impl(
                namespace=params.get("namespace", "default"),
                deployment_name=params.get("deployment_name"),
                state=state,
            )

        if name == "scale_deployment":
            return scale_deployment_impl(
                namespace=params.get("namespace", "default"),
                deployment_name=params["deployment_name"],
                replicas=int(params["replicas"]),
                state=state,
            )

        if name == "get_service":
            return get_service_impl(
                namespace=params.get("namespace", "default"),
                service_name=params.get("service_name"),
                state=state,
            )

        if name == "get_ingress":
            return get_ingress_impl(
                namespace=params.get("namespace", "default"),
                ingress_name=params.get("ingress_name"),
                state=state,
            )

        if name == "get_configmap":
            return get_configmap_impl(
                namespace=params.get("namespace", "default"),
                configmap_name=params["configmap_name"],
                state=state,
            )

        if name == "get_pvc_status":
            return get_pvc_status_impl(
                namespace=params.get("namespace", "default"),
                pvc_name=params.get("pvc_name"),
                state=state,
            )

        if name == "apply_patch":
            return apply_patch_impl(
                namespace=params.get("namespace", "default"),
                resource_kind=params["resource_kind"],
                resource_name=params["resource_name"],
                patch=params["patch"],
                state=state,
            )

        if name == "reset_cluster_state":
            return reset_cluster_state_impl(
                scenario=params.get("scenario"),
                state_manager=self._manager,
            )

        raise MCPSubprocessError(
            detail=f"Unknown tool {name!r} — not registered in InMemoryMCPClient.",
            tool_name=name,
        )


def _serialise(result: Any) -> Any:
    """Serialise a tool impl return value to plain Python types.

    Replicates the serialisation performed by the FastMCP ``@mcp.tool()``
    wrapper before writing JSON to the stdio transport.

    Args:
        result: Raw return value from a ``*_impl`` function.

    Returns:
        A plain dict, a list of plain dicts, or the original value when
        neither a Pydantic model nor a list is detected.
    """
    if result is None:
        return {}
    if isinstance(result, list):
        return [
            item.model_dump() if hasattr(item, "model_dump") else item
            for item in result
        ]
    if hasattr(result, "model_dump"):
        return result.model_dump()
    return result


_CLB_CHUNKS: list[dict[str, Any]] = [
    {
        "content": (
            "CrashLoopBackOff is a Kubernetes pod status that indicates a container "
            "is repeatedly failing and being restarted by the kubelet. The exponential "
            "back-off timer (starting at 10s, capping at 5 minutes) prevents runaway "
            "restart storms. Root causes include: application startup exceptions, "
            "misconfigured environment variables or secrets, missing ConfigMap keys, "
            "OOMKilled on startup, or a bad image entrypoint."
        ),
        "metadata": {
            "source_file": "crashloopbackoff.md",
            "section": "Overview",
            "issue_name": "CrashLoopBackOff",
        },
        "score": 0.94,
    },
    {
        "content": (
            "Remediation steps for CrashLoopBackOff:\n"
            "1. Run `kubectl logs <pod> --previous` to read the last crash output.\n"
            "2. Check environment variables and mounted secrets for correctness.\n"
            "3. If the image is bad, update the deployment to a known-good tag.\n"
            "4. If resources are insufficient, adjust requests/limits.\n"
            "5. Restart the pod after fixing the root cause using "
            "`kubectl rollout restart deployment/<name>`.\n"
            "The MCP tool `restart_pod` simulates a pod restart in the in-memory "
            "cluster state, resetting restart_count to 0 and setting phase=Running."
        ),
        "metadata": {
            "source_file": "crashloopbackoff.md",
            "section": "Remediation",
            "issue_name": "CrashLoopBackOff",
        },
        "score": 0.91,
    },
    {
        "content": (
            "Diagnosing CrashLoopBackOff: inspect `get_pod_status` in the "
            "affected namespace to find containers with state_reason=CrashLoopBackOff. "
            "Then call `get_pod_logs` to read the crash output. Check `get_events` "
            "for BackOff reason events. High restart_count (>5) with no progress "
            "indicates the issue is reproducible and not transient. "
            "After restarting the pod, verify by checking that state changes to "
            "'running' and restart_count is reset."
        ),
        "metadata": {
            "source_file": "crashloopbackoff.md",
            "section": "Diagnosis Procedure",
            "issue_name": "CrashLoopBackOff",
        },
        "score": 0.89,
    },
]

_CLB_CONFIDENCE: float = 0.91


@pytest.fixture(scope="session")
def scenarios_path() -> Path:
    """Return the real path to ``cluster_simulation/scenarios/``.

    Returns:
        Absolute ``Path`` to the scenarios directory.
    """
    if not _SCENARIOS_DIR.exists():
        pytest.fail(
            f"Scenarios directory not found: {_SCENARIOS_DIR}. "
            "Ensure the project root is on PYTHONPATH and the scenarios "
            "directory exists."
        )
    return _SCENARIOS_DIR


@pytest.fixture()
def tmp_todo_dir(tmp_path: Path) -> Path:
    """Return a temporary directory for TODO JSON files.

    Uses pytest's built-in ``tmp_path`` fixture so the directory is
    cleaned up automatically after each test.

    Args:
        tmp_path: Pytest-provided temporary directory.

    Returns:
        Path to the ``todos/`` subdirectory within ``tmp_path``.
    """
    todo_dir: Path = tmp_path / "todos"
    todo_dir.mkdir(parents=True, exist_ok=True)
    return todo_dir


@pytest.fixture()
def override_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_todo_dir: Path,
    scenarios_path: Path,
) -> None:
    """Override pydantic-settings fields for the duration of one test.

    Sets environment variables and clears the ``get_settings`` LRU cache
    so every agent reads the test-local paths.  The cache is cleared again
    on teardown to avoid leaking into subsequent tests.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        tmp_todo_dir: Temporary TODO storage path.
        scenarios_path: Real scenarios directory path.
    """
    monkeypatch.setenv("TODO_STORAGE_PATH", str(tmp_todo_dir))
    monkeypatch.setenv("CLUSTER_SCENARIOS_PATH", str(scenarios_path))
    get_settings.cache_clear()
    yield  # type: ignore[misc]
    get_settings.cache_clear()


@pytest.fixture()
def in_memory_mcp_client(
    monkeypatch: pytest.MonkeyPatch,
    scenarios_path: Path,
) -> InMemoryMCPClient:
    """Patch the module-level MCP client singleton with an in-memory version.

    Loads the ``crashloopbackoff`` scenario into a fresh
    ``ClusterStateManager`` and injects an ``InMemoryMCPClient`` as the
    module-level ``_client`` so that ``get_mcp_client()`` returns it.

    No MCP subprocess is spawned and no file descriptors are leaked.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        scenarios_path: Path to the scenarios directory.

    Returns:
        The ``InMemoryMCPClient`` that was injected, so tests can inspect
        or mutate the cluster state directly.
    """
    import backend.mcp.client as _mcp_mod

    manager = ClusterStateManager(scenarios_path=str(scenarios_path))
    manager.load_scenario("crashloopbackoff")

    client = InMemoryMCPClient(manager=manager)
    monkeypatch.setattr(_mcp_mod, "_client", client)
    return client


@pytest.fixture()
def mock_rag_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch the Pinecone retrieval functions used by ``PineconeTool``.

    Replaces ``backend.tools.pinecone_tool.retrieve`` and
    ``backend.tools.pinecone_tool.compute_confidence`` with stubs that
    return pre-canned CrashLoopBackOff chunks.  This keeps the smoke test
    hermetic with respect to Pinecone without mocking the LLM or the RAG
    agent's reasoning loop.

    The returned confidence (0.91) is above the typical supervisor
    threshold, so the Web Search Agent is not triggered.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    import backend.tools.pinecone_tool as _pt_mod

    def _fake_retrieve(query: str, top_k: int = 5) -> list[dict[str, Any]]:
        """Return CrashLoopBackOff chunks regardless of query.

        Args:
            query: Ignored.
            top_k: Ignored.

        Returns:
            The pre-canned ``_CLB_CHUNKS`` list.
        """
        logger.debug("mock_rag_pipeline: retrieve() called with query=%r", query[:60])
        return copy.deepcopy(_CLB_CHUNKS[:top_k])

    def _fake_compute_confidence(chunks: list[dict[str, Any]]) -> float:
        """Return the pre-canned confidence score.

        Args:
            chunks: Ignored.

        Returns:
            ``_CLB_CONFIDENCE`` (0.91).
        """
        return _CLB_CONFIDENCE

    monkeypatch.setattr(_pt_mod, "retrieve", _fake_retrieve)
    monkeypatch.setattr(_pt_mod, "compute_confidence", _fake_compute_confidence)


@pytest.fixture()
def mock_tavily_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch ``TavilyTool._run`` and ``_arun`` to return an empty result list.

    The smoke test's RAG confidence (0.91) should be above the supervisor
    threshold so this tool is not invoked.  This fixture is a safety net
    to prevent accidental Tavily API calls if the threshold is exceeded.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    import backend.tools.tavily_tool as _tt_mod

    def _fake_run(self: Any, query: str, **kwargs: Any) -> list[dict[str, Any]]:
        """Return an empty result list without contacting Tavily.

        Args:
            self: TavilyTool instance (unused).
            query: Ignored.
            **kwargs: Ignored.

        Returns:
            Empty list.
        """
        logger.debug("mock_tavily_tool: _run called (should not normally be reached)")
        return []

    async def _fake_arun(
        self: Any, query: str, **kwargs: Any
    ) -> list[dict[str, Any]]:
        """Async passthrough to ``_fake_run``.

        Args:
            self: TavilyTool instance (unused).
            query: Ignored.
            **kwargs: Ignored.

        Returns:
            Empty list.
        """
        return _fake_run(self, query, **kwargs)

    monkeypatch.setattr(_tt_mod.TavilyTool, "_run", _fake_run)
    monkeypatch.setattr(_tt_mod.TavilyTool, "_arun", _fake_arun)
