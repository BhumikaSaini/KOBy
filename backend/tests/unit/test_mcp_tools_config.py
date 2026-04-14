"""Unit tests for MCP storage, config, events, and utility tools.

All tests operate against in-memory cluster states.  Storage (PVC) and
resource-quota tests use synthetic states because the crashloopbackoff
scenario does not include those resources.  Config, events, and utility
tests use the crashloopbackoff fixture.

Covers:
  backend/mcp/tools/storage.py  — get_pvc_status_impl
  backend/mcp/tools/config.py   — get_configmap_impl, get_resource_quota_impl,
                                   get_events_impl
  backend/mcp/tools/utility.py  — apply_patch_impl
  ClusterStateManager           — reset_to_baseline after write mutations
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from backend.mcp.cluster_state import ClusterStateManager, MCPError
from backend.mcp.tools.config import (
    ConfigMapResult,
    EventsResult,
    ResourceQuotaResult,
    get_configmap_impl,
    get_events_impl,
    get_resource_quota_impl,
)
from backend.mcp.tools.storage import PVCSummary, get_pvc_status_impl
from backend.mcp.tools.utility import ApplyPatchResult, apply_patch_impl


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


@pytest.fixture()
def pvc_state() -> dict:
    """Return a synthetic cluster state containing one PVC in 'data' namespace."""
    return {
        "namespaces": {
            "data": {
                "pvcs": {
                    "postgres-data-postgres-0": {
                        "name": "postgres-data-postgres-0",
                        "namespace": "data",
                        "phase": "Pending",
                        "storage_class": "standard",
                        "access_modes": ["ReadWriteOnce"],
                        "capacity": "10Gi",
                        "bound_pv": None,
                        "conditions": [],
                    }
                }
            }
        }
    }


@pytest.fixture()
def quota_state() -> dict:
    """Return a synthetic cluster state with a ResourceQuota in 'default' namespace."""
    return {
        "namespaces": {
            "default": {
                "resource_quotas": {
                    "default-quota": {
                        "name": "default-quota",
                        "hard": {"pods": "10", "requests.cpu": "4"},
                        "used": {"pods": "8", "requests.cpu": "3500m"},
                    }
                }
            }
        }
    }


class TestGetPVCStatus:
    """Tests for get_pvc_status_impl."""

    def test_returns_all_pvcs(self, pvc_state: dict) -> None:
        """Returns all PVCs when pvc_name is None."""
        result = get_pvc_status_impl("data", None, pvc_state)
        assert isinstance(result, list)
        assert len(result) == 1
        assert isinstance(result[0], PVCSummary)

    def test_pvc_is_pending_and_unbound(self, pvc_state: dict) -> None:
        """The synthetic PVC is Pending with bound_pv=None."""
        result = get_pvc_status_impl("data", None, pvc_state)
        assert isinstance(result, list)
        pvc = result[0]
        assert pvc.phase == "Pending"
        assert pvc.is_bound is False
        assert pvc.bound_pv is None

    def test_returns_named_pvc(self, pvc_state: dict) -> None:
        """Returns exactly one PVCSummary for a named PVC."""
        result = get_pvc_status_impl("data", "postgres-data-postgres-0", pvc_state)
        assert isinstance(result, list)
        assert len(result) == 1
        assert result[0].name == "postgres-data-postgres-0"

    def test_pvc_capacity_preserved(self, pvc_state: dict) -> None:
        """PVCSummary.capacity matches the stored capacity string."""
        result = get_pvc_status_impl("data", None, pvc_state)
        assert isinstance(result, list)
        assert result[0].capacity == "10Gi"

    def test_not_found_unknown_namespace(self, pvc_state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown namespace."""
        result = get_pvc_status_impl("no-ns", None, pvc_state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"

    def test_not_found_unknown_pvc(self, pvc_state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown PVC name."""
        result = get_pvc_status_impl("data", "ghost-pvc", pvc_state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"


class TestGetConfigMap:
    """Tests for get_configmap_impl."""

    def test_returns_configmap(self, state: dict) -> None:
        """Returns a ConfigMapResult for a known configmap."""
        result = get_configmap_impl(_NAMESPACE, "payment-api-config", state)
        assert isinstance(result, ConfigMapResult)
        assert result.name == "payment-api-config"
        assert result.namespace == _NAMESPACE

    def test_configmap_has_keys(self, state: dict) -> None:
        """Returned ConfigMapResult has at least one data key."""
        result = get_configmap_impl(_NAMESPACE, "payment-api-config", state)
        assert isinstance(result, ConfigMapResult)
        assert result.key_count >= 1
        assert len(result.data) == result.key_count

    def test_configmap_data_values_are_strings(self, state: dict) -> None:
        """All values in ConfigMapResult.data are strings."""
        result = get_configmap_impl(_NAMESPACE, "payment-api-config", state)
        assert isinstance(result, ConfigMapResult)
        assert all(isinstance(v, str) for v in result.data.values())

    def test_not_found_unknown_namespace(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown namespace."""
        result = get_configmap_impl("no-ns", "any-cm", state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"

    def test_not_found_unknown_configmap(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown configmap name."""
        result = get_configmap_impl(_NAMESPACE, "ghost-cm", state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"


class TestGetResourceQuota:
    """Tests for get_resource_quota_impl."""

    def test_no_quota_returns_result_with_has_quota_false(
        self, state: dict
    ) -> None:
        """Returns ResourceQuotaResult with has_quota=False when no quotas exist."""
        result = get_resource_quota_impl(_NAMESPACE, state)
        assert isinstance(result, ResourceQuotaResult)
        assert result.has_quota is False
        assert result.quotas == []

    def test_with_quota_returns_summaries(self, quota_state: dict) -> None:
        """Returns ResourceQuotaResult with has_quota=True and populated quotas."""
        result = get_resource_quota_impl("default", quota_state)
        assert isinstance(result, ResourceQuotaResult)
        assert result.has_quota is True
        assert len(result.quotas) == 1

    def test_quota_near_limit_detection(self, quota_state: dict) -> None:
        """near_limit list is populated when usage >= 80% of hard limit."""
        result = get_resource_quota_impl("default", quota_state)
        assert isinstance(result, ResourceQuotaResult)
        quota = result.quotas[0]
        # pods: 8/10 = 80% → should be in near_limit
        assert "pods" in quota.near_limit

    def test_quota_hard_and_used_preserved(self, quota_state: dict) -> None:
        """QuotaSummary.hard and .used match the stored values."""
        result = get_resource_quota_impl("default", quota_state)
        assert isinstance(result, ResourceQuotaResult)
        q = result.quotas[0]
        assert q.hard["pods"] == "10"
        assert q.used["pods"] == "8"

    def test_not_found_unknown_namespace(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown namespace."""
        result = get_resource_quota_impl("no-ns", state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"


class TestGetEvents:
    """Tests for get_events_impl."""

    def test_returns_events_result(self, state: dict) -> None:
        """Returns an EventsResult for a namespace with events."""
        result = get_events_impl(_NAMESPACE, None, None, None, state)
        assert isinstance(result, EventsResult)
        assert result.event_count >= 1

    def test_filter_by_event_type_warning(self, state: dict) -> None:
        """Filtering by 'Warning' returns only Warning events."""
        result = get_events_impl(_NAMESPACE, "Warning", None, None, state)
        assert isinstance(result, EventsResult)
        for ev in result.events:
            assert ev.type == "Warning"

    def test_filter_by_involved_name(self, state: dict) -> None:
        """Filtering by involved_name returns only events for that object."""
        pod_name = "payment-api-7d9f8b6c4-xk2mp"
        result = get_events_impl(_NAMESPACE, None, None, pod_name, state)
        assert isinstance(result, EventsResult)
        for ev in result.events:
            assert pod_name in ev.involved_object

    def test_no_filter_returns_all_events(self, state: dict) -> None:
        """No filters returns all events in the namespace."""
        all_result = get_events_impl(_NAMESPACE, None, None, None, state)
        assert isinstance(all_result, EventsResult)
        # The crashloopbackoff scenario has at least one BackOff event
        assert all_result.event_count >= 1

    def test_not_found_unknown_namespace(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown namespace."""
        result = get_events_impl("no-ns", None, None, None, state)
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"


class TestApplyPatch:
    """Tests for apply_patch_impl (write tool)."""

    def test_apply_patch_returns_result(self, state: dict) -> None:
        """Returns ApplyPatchResult for a valid configmap patch."""
        patch = {"data": {"DATABASE_URL": "postgres://new-host:5432/db"}}
        result = apply_patch_impl(
            _NAMESPACE, "configmap", "payment-api-config", patch, state
        )
        assert isinstance(result, ApplyPatchResult)
        assert result.resource_name == "payment-api-config"
        assert "data" in result.patched_fields

    def test_apply_patch_mutates_state(self, state: dict) -> None:
        """Patch is reflected in the configmap data after apply."""
        patch = {"data": {"NEW_KEY": "new-value"}}
        apply_patch_impl(_NAMESPACE, "configmap", "payment-api-config", patch, state)
        cm = state["namespaces"][_NAMESPACE]["configmaps"]["payment-api-config"]
        assert cm["data"]["NEW_KEY"] == "new-value"

    def test_apply_patch_to_deployment(self, state: dict) -> None:
        """apply_patch works for deployments as well as configmaps."""
        patch = {"replicas_desired": 5}
        result = apply_patch_impl(
            _NAMESPACE, "deployment", _DEPLOYMENT_NAME, patch, state
        )
        assert isinstance(result, ApplyPatchResult)
        assert (
            state["namespaces"][_NAMESPACE]["deployments"][_DEPLOYMENT_NAME][
                "replicas_desired"
            ]
            == 5
        )

    def test_empty_patch_returns_invalid_params_error(self, state: dict) -> None:
        """An empty patch dict returns MCPError INVALID_PARAMS."""
        result = apply_patch_impl(
            _NAMESPACE, "configmap", "payment-api-config", {}, state
        )
        assert isinstance(result, MCPError)
        assert result.code == "INVALID_PARAMS"

    def test_unknown_resource_kind_returns_error(self, state: dict) -> None:
        """An unsupported resource kind returns MCPError INVALID_PARAMS."""
        result = apply_patch_impl(
            _NAMESPACE, "fluxcapacitor", "whatever", {"x": 1}, state
        )
        assert isinstance(result, MCPError)
        assert result.code == "INVALID_PARAMS"

    def test_not_found_unknown_namespace(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown namespace."""
        result = apply_patch_impl(
            "no-ns", "configmap", "payment-api-config", {"data": {"k": "v"}}, state
        )
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"

    def test_not_found_unknown_resource(self, state: dict) -> None:
        """Returns MCPError NOT_FOUND for an unknown resource name."""
        result = apply_patch_impl(
            _NAMESPACE, "configmap", "ghost-cm", {"data": {"k": "v"}}, state
        )
        assert isinstance(result, MCPError)
        assert result.code == "NOT_FOUND"

    def test_patch_fields_listed_in_result(self, state: dict) -> None:
        """patched_fields in the result names the top-level keys that changed."""
        patch = {"data": {"KEY_A": "val-a"}, "metadata": {"label": "x"}}
        result = apply_patch_impl(
            _NAMESPACE, "configmap", "payment-api-config", patch, state
        )
        assert isinstance(result, ApplyPatchResult)
        assert set(result.patched_fields) >= {"data"}


class TestResetClusterStateTool:
    """Tests for reset behaviour: apply write mutations then reset_to_baseline."""

    def test_reset_after_patch_restores_configmap(self, tmp_path: Path) -> None:
        """After apply_patch, reset_to_baseline restores the original configmap."""
        scenario: dict = {
            "namespaces": {
                "default": {
                    "configmaps": {
                        "my-cm": {"name": "my-cm", "data": {"key": "original"}}
                    }
                }
            }
        }
        (tmp_path / "reset-test.json").write_text(
            json.dumps(scenario), encoding="utf-8"
        )
        mgr = ClusterStateManager(scenarios_path=str(tmp_path))
        mgr.load_scenario("reset-test")

        apply_patch_impl(
            "default",
            "configmap",
            "my-cm",
            {"data": {"key": "mutated"}},
            mgr.current_state,
        )
        assert (
            mgr.current_state["namespaces"]["default"]["configmaps"]["my-cm"]["data"][
                "key"
            ]
            == "mutated"
        )

        mgr.reset_to_baseline()
        assert (
            mgr.current_state["namespaces"]["default"]["configmaps"]["my-cm"]["data"][
                "key"
            ]
            == "original"
        )

    def test_baseline_unchanged_after_multiple_write_reset_cycles(
        self, tmp_path: Path
    ) -> None:
        """baseline_state remains unchanged after several write+reset cycles."""
        scenario: dict = {
            "namespaces": {
                "ns": {
                    "configmaps": {
                        "cm": {"name": "cm", "data": {"v": "0"}}
                    }
                }
            }
        }
        (tmp_path / "multi.json").write_text(json.dumps(scenario), encoding="utf-8")
        mgr = ClusterStateManager(scenarios_path=str(tmp_path))
        mgr.load_scenario("multi")

        for i in range(3):
            apply_patch_impl(
                "ns", "configmap", "cm", {"data": {"v": str(i)}}, mgr.current_state
            )
            mgr.reset_to_baseline()

        assert (
            mgr.baseline_state["namespaces"]["ns"]["configmaps"]["cm"]["data"]["v"]
            == "0"
        )

    def test_reset_active_scenario_unchanged(self, tmp_path: Path) -> None:
        """active_scenario name is preserved after reset_to_baseline."""
        scenario: dict = {"namespaces": {"default": {}}}
        (tmp_path / "my-scenario.json").write_text(
            json.dumps(scenario), encoding="utf-8"
        )
        mgr = ClusterStateManager(scenarios_path=str(tmp_path))
        mgr.load_scenario("my-scenario")
        mgr.reset_to_baseline()
        assert mgr.active_scenario == "my-scenario"
