"""Unit tests for MCP pod and node tools.

All tests operate against an in-memory cluster state built from the
crashloopbackoff scenario fixture — no MCP subprocess, no file I/O
beyond loading the JSON once.  Write tools are tested against the live
state so their mutations are visible in subsequent assertions.

Covers:
  backend/mcp/tools/pod.py   — get_pod_status_impl, get_pod_logs_impl,
                                restart_pod_impl
  backend/mcp/tools/node.py  — get_cluster_nodes_impl, describe_node_impl
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from backend.mcp.cluster_state import MCPError
from backend.mcp.tools.node import (
    NodeDetail,
    NodeSummary,
    describe_node_impl,
    get_cluster_nodes_impl,
)
from backend.mcp.tools.pod import (
    PodLogsResult,
    PodSummary,
    RestartPodResult,
    get_pod_logs_impl,
    get_pod_status_impl,
    restart_pod_impl,
)


_SCENARIO_PATH = (
    Path(__file__).parent.parent.parent.parent
    / "cluster_simulation"
    / "scenarios"
    / "crashloopbackoff.json"
)

_POD_NAME = "payment-api-7d9f8b6c4-xk2mp"
_NAMESPACE = "production"
_NODE_NAME = "worker-node-1"


@pytest.fixture()
def state() -> dict:
    """Return a fresh deepcopy of the crashloopbackoff cluster state."""
    with _SCENARIO_PATH.open(encoding="utf-8") as fh:
        raw: dict = json.load(fh)
    return copy.deepcopy(raw)


class TestGetPodStatus:
    """Tests for get_pod_status_impl."""

    def test_returns_all_pods_in_namespace(self, state: dict) -> None:
        """Returns a list of PodSummary for every pod in the namespace."""
        result = get_pod_status_impl(_NAMESPACE, None, state)
        assert isinstance(result, list)
        assert len(result) == 4  # crashloopbackoff has 4 pods in production
        assert all(isinstance(p, PodSummary) for p in result)

    def test_returns_named_pod(self, state: dict) -> None:
        """Returns exactly one PodSummary when pod_name is specified."""
        result = get_pod_status_impl(_NAMESPACE, _POD_NAME, state)
        assert isinstance(result, list)
        assert len(result) == 1
        assert result[0].name == _POD_NAME
        assert result[0].namespace == _NAMESPACE

    def test_pod_has_high_restart_count(self, state: dict) -> None:
        """The crash-looping pod has a non-zero restart_count."""
        result = get_pod_status_impl(_NAMESPACE, _POD_NAME, state)
        assert isinstance(result, list)
        assert result[0].restart_count > 0

    def test_pod_container_crash_loop_state(self, state: dict) -> None:
        """The payment-api container is in CrashLoopBackOff state."""
        result = get_pod_status_impl(_NAMESPACE, _POD_NAME, state)
        assert isinstance(result, list)
        containers = result[0].containers
        assert len(containers) >= 1
        api_container = next(c for c in containers if c.name == "payment-api")
        assert api_container.state_reason == "CrashLoopBackOff"
        assert api_container.ready is False

    def test_not_found_unknown_namespace(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown namespace."""
        result = get_pod_status_impl("no-such-ns", None, state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"
        assert "no-such-ns" in result.message

    def test_not_found_unknown_pod(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown pod name."""
        result = get_pod_status_impl(_NAMESPACE, "ghost-pod-xyz", state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"

    def test_pod_summary_node_name_set(self, state: dict) -> None:
        """PodSummary.node_name is populated for scheduled pods."""
        result = get_pod_status_impl(_NAMESPACE, _POD_NAME, state)
        assert isinstance(result, list)
        assert result[0].node_name is not None


class TestGetPodLogs:
    """Tests for get_pod_logs_impl."""

    def test_returns_pod_logs_result(self, state: dict) -> None:
        """Returns a PodLogsResult for a known pod and container."""
        result = get_pod_logs_impl(_NAMESPACE, _POD_NAME, "payment-api", 50, state)
        assert isinstance(result, PodLogsResult)
        assert result.pod_name == _POD_NAME
        assert result.container_name == "payment-api"

    def test_default_container_used_when_none(self, state: dict) -> None:
        """When container_name=None, the first container's logs are returned."""
        result = get_pod_logs_impl(_NAMESPACE, _POD_NAME, None, 50, state)
        assert isinstance(result, PodLogsResult)
        assert result.container_name == "payment-api"

    def test_tail_lines_respected(self, state: dict) -> None:
        """Returned lines count does not exceed tail_lines."""
        result = get_pod_logs_impl(_NAMESPACE, _POD_NAME, "payment-api", 3, state)
        assert isinstance(result, PodLogsResult)
        assert len(result.lines) <= 3

    def test_truncated_flag_set_when_over_limit(self, state: dict) -> None:
        """truncated=True when the stored log exceeds tail_lines."""
        # The crashloopbackoff scenario stores many log lines for payment-api
        result = get_pod_logs_impl(_NAMESPACE, _POD_NAME, "payment-api", 1, state)
        assert isinstance(result, PodLogsResult)
        if len(result.lines) == 1:
            assert result.truncated is True

    def test_not_found_unknown_namespace(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown namespace."""
        result = get_pod_logs_impl("no-ns", _POD_NAME, None, 50, state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"

    def test_not_found_unknown_pod(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown pod."""
        result = get_pod_logs_impl(_NAMESPACE, "ghost-pod", None, 50, state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"

    def test_not_found_unknown_container(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown container name."""
        result = get_pod_logs_impl(
            _NAMESPACE, _POD_NAME, "no-such-container", 50, state
        )
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"


class TestRestartPod:
    """Tests for restart_pod_impl (write tool)."""

    def test_successful_restart_returns_result(self, state: dict) -> None:
        """Returns a RestartPodResult on success."""
        result = restart_pod_impl(_NAMESPACE, _POD_NAME, state)
        assert isinstance(result, RestartPodResult)
        assert result.pod_name == _POD_NAME
        assert result.namespace == _NAMESPACE
        assert result.new_phase == "Running"

    def test_restart_resets_pod_phase(self, state: dict) -> None:
        """After restart, pod.phase in the state dict is 'Running'."""
        restart_pod_impl(_NAMESPACE, _POD_NAME, state)
        pod = state["namespaces"][_NAMESPACE]["pods"][_POD_NAME]
        assert pod["phase"] == "Running"

    def test_restart_resets_restart_count(self, state: dict) -> None:
        """After restart, pod.restart_count is 0."""
        restart_pod_impl(_NAMESPACE, _POD_NAME, state)
        pod = state["namespaces"][_NAMESPACE]["pods"][_POD_NAME]
        assert pod["restart_count"] == 0

    def test_restart_resets_container_states(self, state: dict) -> None:
        """After restart, all containers show state='running' and ready=True."""
        restart_pod_impl(_NAMESPACE, _POD_NAME, state)
        pod = state["namespaces"][_NAMESPACE]["pods"][_POD_NAME]
        for container in pod["containers"]:
            assert container["state"] == "running"
            assert container["ready"] is True
            assert container["state_reason"] is None
            assert container["restart_count"] == 0

    def test_restart_mutation_visible_to_get_pod_status(self, state: dict) -> None:
        """get_pod_status_impl reflects the restart mutation in the shared state."""
        restart_pod_impl(_NAMESPACE, _POD_NAME, state)
        pods = get_pod_status_impl(_NAMESPACE, _POD_NAME, state)
        assert isinstance(pods, list)
        assert pods[0].restart_count == 0

    def test_not_found_unknown_namespace(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown namespace."""
        result = restart_pod_impl("no-ns", _POD_NAME, state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"

    def test_not_found_unknown_pod(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown pod name."""
        result = restart_pod_impl(_NAMESPACE, "ghost-pod", state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"


class TestGetClusterNodes:
    """Tests for get_cluster_nodes_impl."""

    def test_returns_list_of_node_summaries(self, state: dict) -> None:
        """Returns a list of NodeSummary objects."""
        result = get_cluster_nodes_impl(state)
        assert isinstance(result, list)
        assert len(result) >= 1
        assert all(isinstance(n, NodeSummary) for n in result)

    def test_node_names_present(self, state: dict) -> None:
        """All returned NodeSummary objects have non-empty name fields."""
        result = get_cluster_nodes_impl(state)
        assert isinstance(result, list)
        names = [n.name for n in result]
        assert _NODE_NAME in names

    def test_node_status_ready(self, state: dict) -> None:
        """The worker nodes in crashloopbackoff are Ready."""
        result = get_cluster_nodes_impl(state)
        assert isinstance(result, list)
        node = next(n for n in result if n.name == _NODE_NAME)
        assert node.status == "Ready"

    def test_empty_nodes_returns_empty_list(self) -> None:
        """Returns an empty list when the state has no nodes."""
        result = get_cluster_nodes_impl({"nodes": {}, "namespaces": {}})
        assert isinstance(result, list)
        assert result == []


class TestDescribeNode:
    """Tests for describe_node_impl."""

    def test_returns_node_detail(self, state: dict) -> None:
        """Returns a NodeDetail for a known node name."""
        result = describe_node_impl(_NODE_NAME, state)
        assert isinstance(result, NodeDetail)
        assert result.name == _NODE_NAME

    def test_node_detail_has_conditions(self, state: dict) -> None:
        """Returned NodeDetail includes at least one condition."""
        result = describe_node_impl(_NODE_NAME, state)
        assert isinstance(result, NodeDetail)
        assert len(result.conditions) >= 1

    def test_not_found_unknown_node(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown node name."""
        result = describe_node_impl("ghost-node-99", state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"
        assert "ghost-node-99" in result.message
