"""Unit tests for MCP workload and network tools.

All tests operate against an in-memory cluster state derived from the
crashloopbackoff scenario.  No MCP subprocess, no file I/O beyond the
initial JSON load.

Covers:
  backend/mcp/tools/workload.py — get_deployment_impl, scale_deployment_impl
  backend/mcp/tools/network.py  — get_service_impl, get_ingress_impl
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from backend.mcp.cluster_state import MCPError
from backend.mcp.tools.network import (
    IngressSummary,
    ServiceSummary,
    get_ingress_impl,
    get_service_impl,
)
from backend.mcp.tools.workload import (
    DeploymentSummary,
    ScaleDeploymentResult,
    get_deployment_impl,
    scale_deployment_impl,
)


_SCENARIO_PATH = (
    Path(__file__).parent.parent.parent.parent
    / "cluster_simulation"
    / "scenarios"
    / "crashloopbackoff.json"
)
_NAMESPACE = "production"
_DEPLOYMENT_NAME = "payment-api"


@pytest.fixture()
def state() -> dict:
    """Return a fresh deepcopy of the crashloopbackoff cluster state."""
    with _SCENARIO_PATH.open(encoding="utf-8") as fh:
        raw: dict = json.load(fh)
    return copy.deepcopy(raw)


class TestGetDeployment:
    """Tests for get_deployment_impl."""

    def test_returns_all_deployments_in_namespace(self, state: dict) -> None:
        """Returns all deployments when deployment_name is None."""
        result = get_deployment_impl(_NAMESPACE, None, state)
        assert isinstance(result, list)
        assert len(result) == 2  # payment-api + postgres-primary
        assert all(isinstance(d, DeploymentSummary) for d in result)

    def test_returns_named_deployment(self, state: dict) -> None:
        """Returns exactly one DeploymentSummary for a named deployment."""
        result = get_deployment_impl(_NAMESPACE, _DEPLOYMENT_NAME, state)
        assert isinstance(result, list)
        assert len(result) == 1
        assert result[0].name == _DEPLOYMENT_NAME

    def test_deployment_has_replica_fields(self, state: dict) -> None:
        """Returned DeploymentSummary has populated replica count fields."""
        result = get_deployment_impl(_NAMESPACE, _DEPLOYMENT_NAME, state)
        assert isinstance(result, list)
        dep = result[0]
        assert dep.replicas_desired == 3
        assert isinstance(dep.replicas_ready, int)

    def test_deployment_namespace_field(self, state: dict) -> None:
        """DeploymentSummary.namespace matches the queried namespace."""
        result = get_deployment_impl(_NAMESPACE, _DEPLOYMENT_NAME, state)
        assert isinstance(result, list)
        assert result[0].namespace == _NAMESPACE

    def test_not_found_unknown_namespace(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown namespace."""
        result = get_deployment_impl("no-ns", None, state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"
        assert "no-ns" in result.message

    def test_not_found_unknown_deployment(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown deployment name."""
        result = get_deployment_impl(_NAMESPACE, "ghost-deploy", state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"

    def test_deployment_resource_limits_present(self, state: dict) -> None:
        """DeploymentSummary has resource_limits and resource_requests dicts."""
        result = get_deployment_impl(_NAMESPACE, _DEPLOYMENT_NAME, state)
        assert isinstance(result, list)
        dep = result[0]
        assert isinstance(dep.resource_limits, dict)
        assert isinstance(dep.resource_requests, dict)


class TestScaleDeployment:
    """Tests for scale_deployment_impl (write tool)."""

    def test_successful_scale_returns_result(self, state: dict) -> None:
        """Returns a ScaleDeploymentResult on success."""
        result = scale_deployment_impl(_NAMESPACE, _DEPLOYMENT_NAME, 5, state)
        assert isinstance(result, ScaleDeploymentResult)
        assert result.new_replicas == 5
        assert result.previous_replicas == 3

    def test_scale_mutates_state(self, state: dict) -> None:
        """After scale, replicas_desired in state is updated."""
        scale_deployment_impl(_NAMESPACE, _DEPLOYMENT_NAME, 5, state)
        dep = state["namespaces"][_NAMESPACE]["deployments"][_DEPLOYMENT_NAME]
        assert dep["replicas_desired"] == 5

    def test_scale_to_zero_accepted(self, state: dict) -> None:
        """Scaling to 0 replicas is accepted and reflected in state."""
        result = scale_deployment_impl(_NAMESPACE, _DEPLOYMENT_NAME, 0, state)
        assert isinstance(result, ScaleDeploymentResult)
        assert result.new_replicas == 0

    def test_scale_mutation_visible_via_get_deployment(self, state: dict) -> None:
        """get_deployment_impl reflects the scale mutation."""
        scale_deployment_impl(_NAMESPACE, _DEPLOYMENT_NAME, 1, state)
        result = get_deployment_impl(_NAMESPACE, _DEPLOYMENT_NAME, state)
        assert isinstance(result, list)
        assert result[0].replicas_desired == 1

    def test_result_includes_deployment_name(self, state: dict) -> None:
        """ScaleDeploymentResult.deployment_name matches the scaled deployment."""
        result = scale_deployment_impl(_NAMESPACE, _DEPLOYMENT_NAME, 2, state)
        assert isinstance(result, ScaleDeploymentResult)
        assert result.deployment_name == _DEPLOYMENT_NAME

    def test_not_found_unknown_namespace(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown namespace."""
        result = scale_deployment_impl("no-ns", _DEPLOYMENT_NAME, 2, state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"

    def test_not_found_unknown_deployment(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown deployment."""
        result = scale_deployment_impl(_NAMESPACE, "ghost-deploy", 2, state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"


class TestGetService:
    """Tests for get_service_impl."""

    def test_returns_all_services(self, state: dict) -> None:
        """Returns all services when service_name is None."""
        result = get_service_impl(_NAMESPACE, None, state)
        assert isinstance(result, list)
        assert all(isinstance(s, ServiceSummary) for s in result)
        assert len(result) >= 1

    def test_returns_named_service(self, state: dict) -> None:
        """Returns exactly one ServiceSummary for a named service."""
        result = get_service_impl(_NAMESPACE, "payment-api", state)
        assert isinstance(result, list)
        assert len(result) == 1
        assert result[0].name == "payment-api"

    def test_service_has_namespace(self, state: dict) -> None:
        """ServiceSummary.namespace matches the queried namespace."""
        result = get_service_impl(_NAMESPACE, "payment-api", state)
        assert isinstance(result, list)
        assert result[0].namespace == _NAMESPACE

    def test_service_has_endpoint_fields(self, state: dict) -> None:
        """ServiceSummary includes endpoint_count and has_endpoints."""
        result = get_service_impl(_NAMESPACE, "payment-api", state)
        assert isinstance(result, list)
        svc = result[0]
        assert isinstance(svc.endpoint_count, int)
        assert isinstance(svc.has_endpoints, bool)

    def test_not_found_unknown_namespace(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown namespace."""
        result = get_service_impl("no-ns", None, state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"

    def test_not_found_unknown_service(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown service name."""
        result = get_service_impl(_NAMESPACE, "ghost-svc", state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"


class TestGetIngress:
    """Tests for get_ingress_impl."""

    def test_returns_all_ingresses(self, state: dict) -> None:
        """Returns all ingresses when ingress_name is None."""
        result = get_ingress_impl(_NAMESPACE, None, state)
        assert isinstance(result, list)
        assert all(isinstance(i, IngressSummary) for i in result)

    def test_returns_named_ingress(self, state: dict) -> None:
        """Returns exactly one IngressSummary for a named ingress."""
        result = get_ingress_impl(_NAMESPACE, "payment-api", state)
        assert isinstance(result, list)
        assert len(result) == 1
        assert result[0].name == "payment-api"

    def test_ingress_has_rule_count(self, state: dict) -> None:
        """IngressSummary.rule_count is a non-negative integer."""
        result = get_ingress_impl(_NAMESPACE, "payment-api", state)
        assert isinstance(result, list)
        assert isinstance(result[0].rule_count, int)
        assert result[0].rule_count >= 0

    def test_not_found_unknown_namespace(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown namespace."""
        result = get_ingress_impl("no-ns", None, state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"

    def test_not_found_unknown_ingress(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown ingress name."""
        result = get_ingress_impl(_NAMESPACE, "no-ingress", state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"
