"""MCP tool implementations for apply_patch and reset_cluster_state."""

from __future__ import annotations

import logging

from pydantic import BaseModel

from backend.mcp.cluster_state import ClusterStateManager, MCPError, deep_merge

logger = logging.getLogger(__name__)


class ApplyPatchResult(BaseModel):
    resource_kind: str
    resource_name: str
    namespace: str
    patched_fields: list[str]
    message: str


class ResetClusterStateResult(BaseModel):
    scenario: str | None
    message: str


# Maps lower-cased resource kind names to the JSON collection key in the
# namespace dict. Exhaustive so the tool can patch any supported kind.
_KIND_TO_COLLECTION: dict[str, str] = {
    "pod": "pods",
    "deployment": "deployments",
    "service": "services",
    "configmap": "configmaps",
    "pvc": "pvcs",
    "persistentvolumeclaim": "pvcs",
    "ingress": "ingresses",
    "resourcequota": "resource_quotas",
}


def apply_patch_impl(
    namespace: str,
    resource_kind: str,
    resource_name: str,
    patch: dict,
    state: dict,
) -> ApplyPatchResult | MCPError:
    """Deep-merge *patch* into a named resource in the cluster state.

    Merge depth is capped at 3 levels; keys at depth > 3 overwrite outright.
    Mutates ``state`` in place.
    """
    if not patch:
        return MCPError(code="INVALID_PARAMS", message="Patch dict must not be empty.")

    col: str | None = _KIND_TO_COLLECTION.get(resource_kind.lower())
    if col is None:
        supported = sorted(set(_KIND_TO_COLLECTION.keys()))
        return MCPError(
            code="INVALID_PARAMS",
            message=f"Unknown resource kind {resource_kind!r}. Supported kinds: {supported}",
        )

    ns: dict | None = state.get("namespaces", {}).get(namespace)
    if ns is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Namespace {namespace!r} not found in cluster state.",
        )

    target: dict | None = ns.get(col, {}).get(resource_name)
    if target is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"{resource_kind} {resource_name!r} not found in namespace {namespace!r}.",
        )

    _, patched_fields = deep_merge(target, patch, depth=0, max_depth=3)
    logger.info(
        "apply_patch: %s/%s in %r → fields %s",
        resource_kind, resource_name, namespace, patched_fields,
    )

    return ApplyPatchResult(
        resource_kind=resource_kind,
        resource_name=resource_name,
        namespace=namespace,
        patched_fields=patched_fields,
        message=(
            f"Successfully patched {resource_kind}/{resource_name} "
            f"in namespace {namespace!r}. Modified fields: {patched_fields}"
        ),
    )


def reset_cluster_state_impl(
    scenario: str | None,
    state_manager: ClusterStateManager,
) -> ResetClusterStateResult | MCPError:
    """Reset or replace the active cluster state.

    When *scenario* is None, restores current_state to a fresh deepcopy of
    baseline_state. When *scenario* is a string, loads that scenario JSON file
    as both the new baseline and current state.
    """
    if scenario is not None:
        try:
            state_manager.load_scenario(scenario)
        except FileNotFoundError as exc:
            return MCPError(code="NOT_FOUND", message=str(exc))
        except (ValueError, Exception) as exc:  # noqa: BLE001
            return MCPError(
                code="STATE_ERROR",
                message=f"Failed to load scenario {scenario!r}: {exc}",
            )
        active = state_manager.active_scenario
        return ResetClusterStateResult(
            scenario=active,
            message=f"Scenario {active!r} loaded successfully.",
        )

    if not state_manager.has_scenario:
        return MCPError(
            code="STATE_ERROR",
            message="No scenario is currently loaded. Provide a scenario name to load one.",
        )

    state_manager.reset_to_baseline()
    return ResetClusterStateResult(
        scenario=state_manager.active_scenario,
        message=(
            f"Cluster state reset to baseline for scenario "
            f"{state_manager.active_scenario!r}."
        ),
    )
