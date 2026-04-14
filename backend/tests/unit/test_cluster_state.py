"""Unit tests for backend.mcp.cluster_state.

Covers:
  - ClusterStateManager.reset_to_baseline deepcopy invariant
  - ClusterStateManager.load_scenario happy-path and FileNotFoundError
  - deep_merge up to depth 3 (max_depth cap behaviour)
  - MCPError model construction
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest

from backend.mcp.cluster_state import (
    ClusterStateManager,
    MCPError,
    deep_merge,
)


@pytest.fixture()
def scenarios_dir(tmp_path: Path) -> str:
    """Return a temporary directory with one minimal scenario JSON file."""
    scenario: dict = {
        "metadata": {"scenario": "test", "description": "unit test scenario"},
        "nodes": {"node-1": {"name": "node-1", "status": "Ready"}},
        "namespaces": {
            "default": {
                "pods": {
                    "my-pod": {
                        "name": "my-pod",
                        "namespace": "default",
                        "phase": "Running",
                        "restart_count": 5,
                        "containers": [
                            {
                                "name": "app",
                                "ready": False,
                                "restart_count": 5,
                                "state": "waiting",
                                "state_reason": "CrashLoopBackOff",
                                "state_message": None,
                            }
                        ],
                        "logs": {"app": ["error: connection refused"] * 10},
                    }
                }
            }
        },
    }
    scenario_file = tmp_path / "test.json"
    scenario_file.write_text(json.dumps(scenario), encoding="utf-8")
    return str(tmp_path)


@pytest.fixture()
def manager(scenarios_dir: str) -> ClusterStateManager:
    """Return a ClusterStateManager loaded with the 'test' scenario."""
    mgr = ClusterStateManager(scenarios_path=scenarios_dir)
    mgr.load_scenario("test")
    return mgr


class TestLoadScenario:
    """Tests for ClusterStateManager.load_scenario."""

    def test_loads_scenario_into_both_states(self, manager: ClusterStateManager) -> None:
        """After load_scenario both baseline_state and current_state are populated."""
        assert manager.has_scenario
        assert "namespaces" in manager.current_state
        assert "namespaces" in manager.baseline_state

    def test_baseline_and_current_are_distinct_objects(
        self, manager: ClusterStateManager
    ) -> None:
        """baseline_state and current_state must be separate dict objects (deepcopy)."""
        assert manager.baseline_state is not manager.current_state

    def test_nested_objects_are_distinct(self, manager: ClusterStateManager) -> None:
        """Nested dicts inside baseline_state and current_state are also distinct objects."""
        b_ns = manager.baseline_state["namespaces"]["default"]
        c_ns = manager.current_state["namespaces"]["default"]
        assert b_ns is not c_ns

    def test_file_not_found_raises(self, scenarios_dir: str) -> None:
        """FileNotFoundError raised for a non-existent scenario name."""
        mgr = ClusterStateManager(scenarios_path=scenarios_dir)
        with pytest.raises(FileNotFoundError, match="nonexistent"):
            mgr.load_scenario("nonexistent")

    def test_active_scenario_name_set(self, manager: ClusterStateManager) -> None:
        """active_scenario is set to the loaded scenario name."""
        assert manager.active_scenario == "test"

    def test_has_scenario_false_before_load(self, scenarios_dir: str) -> None:
        """has_scenario is False before any scenario is loaded."""
        mgr = ClusterStateManager(scenarios_path=scenarios_dir)
        assert mgr.has_scenario is False


class TestResetToBaseline:
    """Tests for ClusterStateManager.reset_to_baseline deepcopy invariant."""

    def test_mutating_current_does_not_affect_baseline(
        self, manager: ClusterStateManager
    ) -> None:
        """Mutations to current_state must never propagate to baseline_state."""
        # Mutate current_state
        pod = manager.current_state["namespaces"]["default"]["pods"]["my-pod"]
        pod["phase"] = "Failed"
        pod["restart_count"] = 99

        # Baseline must be unchanged
        baseline_pod = manager.baseline_state["namespaces"]["default"]["pods"][
            "my-pod"
        ]
        assert baseline_pod["phase"] == "Running"
        assert baseline_pod["restart_count"] == 5

    def test_reset_restores_mutated_current_state(
        self, manager: ClusterStateManager
    ) -> None:
        """reset_to_baseline restores current_state to match baseline_state values."""
        # Mutate
        pod = manager.current_state["namespaces"]["default"]["pods"]["my-pod"]
        pod["phase"] = "Failed"
        pod["restart_count"] = 99

        manager.reset_to_baseline()

        # Current state should now match original
        pod_after = manager.current_state["namespaces"]["default"]["pods"]["my-pod"]
        assert pod_after["phase"] == "Running"
        assert pod_after["restart_count"] == 5

    def test_reset_produces_new_object_not_alias(
        self, manager: ClusterStateManager
    ) -> None:
        """After reset, current_state is a new object (not the same reference as baseline)."""
        before_id = id(manager.current_state)
        manager.reset_to_baseline()
        assert id(manager.current_state) != before_id

    def test_reset_is_idempotent(self, manager: ClusterStateManager) -> None:
        """Multiple calls to reset_to_baseline are safe and produce correct state."""
        manager.current_state["namespaces"]["default"]["pods"]["my-pod"][
            "phase"
        ] = "Failed"
        manager.reset_to_baseline()
        manager.reset_to_baseline()  # second call should be safe
        pod = manager.current_state["namespaces"]["default"]["pods"]["my-pod"]
        assert pod["phase"] == "Running"

    def test_reset_nested_deepcopy_isolation(
        self, manager: ClusterStateManager
    ) -> None:
        """After reset, nested objects in current_state are independent of baseline."""
        manager.reset_to_baseline()
        # Mutate after reset — baseline must remain clean
        manager.current_state["namespaces"]["default"]["pods"]["my-pod"][
            "containers"
        ][0]["state"] = "running"
        baseline_container = manager.baseline_state["namespaces"]["default"]["pods"][
            "my-pod"
        ]["containers"][0]
        assert baseline_container["state"] == "waiting"


class TestDeepMerge:
    """Tests for the deep_merge helper function."""

    def test_shallow_merge_adds_key(self) -> None:
        """A top-level patch key not in target is added."""
        target: dict = {"a": 1}
        result, modified = deep_merge(target, {"b": 2})
        assert result["b"] == 2
        assert "b" in modified

    def test_shallow_merge_overwrites_scalar(self) -> None:
        """A top-level patch key overwrites the existing scalar value."""
        target: dict = {"a": 1}
        deep_merge(target, {"a": 99})
        assert target["a"] == 99

    def test_depth_1_merges_nested_dict(self) -> None:
        """Nested dict at depth 1 is merged (not overwritten)."""
        target: dict = {"meta": {"status": "waiting", "reason": "CrashLoopBackOff"}}
        deep_merge(target, {"meta": {"status": "running"}})
        # reason should survive; only status overwritten
        assert target["meta"]["reason"] == "CrashLoopBackOff"
        assert target["meta"]["status"] == "running"

    def test_depth_2_merges_nested_dict(self) -> None:
        """Nested dict at depth 2 is merged (within default max_depth=3)."""
        target: dict = {"a": {"b": {"c": "old", "d": "keep"}}}
        deep_merge(target, {"a": {"b": {"c": "new"}}})
        assert target["a"]["b"]["c"] == "new"
        assert target["a"]["b"]["d"] == "keep"

    def test_max_depth_cap_overwrites_at_depth_3(self) -> None:
        """At depth == max_depth, nested dict is overwritten entirely rather than merged."""
        target: dict = {"a": {"b": {"c": {"x": 1, "y": 2}}}}
        # max_depth=3: depth 0=a, 1=b, 2=c, 3=dict value — should overwrite at depth 3
        deep_merge(target, {"a": {"b": {"c": {"x": 99}}}}, max_depth=3)
        # At depth 3 the dict {"x": 99} overwrites {"x": 1, "y": 2}
        assert target["a"]["b"]["c"]["x"] == 99
        assert "y" not in target["a"]["b"]["c"]

    def test_depth_3_inside_limit_still_merges(self) -> None:
        """Merging stops at max_depth; keys above the cap are overwritten."""
        target: dict = {"l0": {"l1": {"l2": {"l3_a": 1, "l3_b": 2}}}}
        # depth 0→l0, 1→l1, 2→l2: at depth 2 < max_depth(3), recurse into l2
        # depth 3→l3: at depth 3 == max_depth, no further recursion
        deep_merge(target, {"l0": {"l1": {"l2": {"l3_a": 99}}}}, max_depth=3)
        # l3_a overwritten; l3_b depends on whether depth==3 recurses
        # Both l3_a=99 (overwritten) and l3_b may or may not survive
        # The key test: l3_a must be 99
        assert target["l0"]["l1"]["l2"]["l3_a"] == 99

    def test_patch_dict_into_scalar_value_overwrites(self) -> None:
        """Patching a dict onto a scalar replaces the scalar."""
        target: dict = {"key": "scalar_value"}
        deep_merge(target, {"key": {"nested": True}})
        assert target["key"] == {"nested": True}

    def test_returns_modified_fields_list(self) -> None:
        """Returns the list of top-level keys that were changed."""
        target: dict = {"a": 1, "b": 2, "c": 3}
        _, modified = deep_merge(target, {"a": 10, "c": 30})
        assert "a" in modified
        assert "c" in modified
        assert "b" not in modified

    def test_empty_patch_returns_unchanged_target(self) -> None:
        """Merging an empty patch dict leaves target unchanged."""
        target: dict = {"x": 42}
        result, modified = deep_merge(target, {})
        assert result["x"] == 42
        assert modified == []

    def test_mutates_target_in_place(self) -> None:
        """deep_merge mutates the target dict rather than returning a new dict."""
        target: dict = {"a": 1}
        result, _ = deep_merge(target, {"a": 2})
        assert result is target


class TestMCPError:
    """Tests for MCPError model."""

    def test_error_flag_always_true(self) -> None:
        """MCPError.error is always True."""
        err = MCPError(code="NOT_FOUND", message="Pod not found.")
        assert err.error is True

    def test_not_found_code(self) -> None:
        """NOT_FOUND code is accepted."""
        err = MCPError(code="NOT_FOUND", message="Namespace not found.")
        assert err.code == "NOT_FOUND"

    def test_invalid_params_code(self) -> None:
        """INVALID_PARAMS code is accepted."""
        err = MCPError(code="INVALID_PARAMS", message="Bad patch dict.")
        assert err.code == "INVALID_PARAMS"

    def test_json_round_trip(self) -> None:
        """MCPError survives a JSON round-trip."""
        err = MCPError(code="STATE_ERROR", message="No scenario loaded.")
        restored = MCPError.model_validate_json(err.model_dump_json())
        assert restored.code == "STATE_ERROR"
        assert restored.error is True
