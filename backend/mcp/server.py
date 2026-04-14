"""KOBy MCP server.

Runs as a subprocess of the FastAPI backend using stdio transport — the
canonical MCP pattern.  The FastAPI backend spawns this module on startup
via ``mcp/client.py``, which exposes a ``call_tool(name, params)`` interface
to all agents.

All tools are registered with the ``@mcp.tool()`` decorator from FastMCP.
The tool logic lives in ``mcp/tools/``.  This file is intentionally thin:
it only wires tool registrations to implementation functions and manages the
ClusterStateManager singleton.

Run as::

    python -m backend.mcp.server

Allowed imports: mcp/tools/, mcp/cluster_state, models/, config/
"""

from __future__ import annotations

import logging
import os

from mcp.server.fastmcp import FastMCP

from backend.mcp.cluster_state import get_state_manager, init_state_manager
from backend.mcp.tools import (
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

# Initialise the state manager before tool registrations execute

_scenarios_path: str = os.environ.get(
    "CLUSTER_SCENARIOS_PATH",
    "/app/cluster_simulation/scenarios",
)
init_state_manager(scenarios_path=_scenarios_path)

# FastMCP server instance

mcp: FastMCP = FastMCP("koby-cluster")


# Read tools


@mcp.tool()
def get_cluster_nodes() -> list[dict]:
    """Return a summary of every node in the cluster.

    Returns:
        List of node summary dicts.  Each contains name, status, roles,
        cpu/memory capacity and allocatable values, taint count, and a
        one-line condition summary.  Returns an error dict when no scenario
        is loaded.
    """
    state = get_state_manager().current_state
    result = get_cluster_nodes_impl(state=state)
    if hasattr(result, "error"):
        return result.model_dump()
    return [r.model_dump() for r in result]


@mcp.tool()
def get_pod_status(
    namespace: str = "default",
    pod_name: str | None = None,
) -> list[dict] | dict:
    """Return status summaries for pods in a namespace.

    Args:
        namespace: Kubernetes namespace to query.  Defaults to ``"default"``.
        pod_name: If provided, return only the pod with this exact name.
            If omitted, return all pods in the namespace.

    Returns:
        List of pod summary dicts, or a single error dict when the namespace
        or named pod does not exist.
    """
    state = get_state_manager().current_state
    result = get_pod_status_impl(
        namespace=namespace,
        pod_name=pod_name,
        state=state,
    )
    if hasattr(result, "error"):
        return result.model_dump()
    return [r.model_dump() for r in result]


@mcp.tool()
def get_pod_logs(
    namespace: str,
    pod_name: str,
    container_name: str | None = None,
    tail_lines: int = 50,
) -> dict:
    """Return the tail of the logs for a container in a pod.

    Args:
        namespace: Namespace containing the pod.
        pod_name: Name of the pod.
        container_name: Container whose logs to fetch.  When omitted the
            first container in the pod's container list is used.
        tail_lines: Maximum number of log lines to return from the end of
            the stored log.  Defaults to 50.

    Returns:
        A dict with ``pod_name``, ``container_name``, ``lines``, and
        ``truncated`` fields, or an error dict when the resource is not found.
    """
    state = get_state_manager().current_state
    result = get_pod_logs_impl(
        namespace=namespace,
        pod_name=pod_name,
        container_name=container_name,
        tail_lines=tail_lines,
        state=state,
    )
    return result.model_dump()


@mcp.tool()
def get_events(
    namespace: str,
    event_type: str | None = None,
    involved_kind: str | None = None,
    involved_name: str | None = None,
) -> dict:
    """Return events from a namespace with optional filters.

    Args:
        namespace: Kubernetes namespace to query.
        event_type: If provided, filter to ``"Normal"`` or ``"Warning"``
            events only.
        involved_kind: If provided, filter to events whose
            ``involved_object.kind`` matches (case-insensitive).
        involved_name: If provided, filter to events whose
            ``involved_object.name`` matches exactly.

    Returns:
        A dict with ``events`` (list) and ``total_count`` fields, or an
        error dict when the namespace does not exist.
    """
    state = get_state_manager().current_state
    result = get_events_impl(
        namespace=namespace,
        event_type=event_type,
        involved_kind=involved_kind,
        involved_name=involved_name,
        state=state,
    )
    return result.model_dump()


@mcp.tool()
def get_resource_quota(namespace: str) -> dict:
    """Return quota usage for all ResourceQuota objects in a namespace.

    Computes ``at_limit`` and ``near_limit`` (>=80% of hard) dynamically.

    Args:
        namespace: Kubernetes namespace to query.

    Returns:
        A dict with ``namespace``, ``has_quota``, and ``quotas`` fields.
        Each quota includes ``hard``, ``used``, ``at_limit``, and
        ``near_limit`` lists.  Returns an error dict when the namespace
        does not exist.
    """
    state = get_state_manager().current_state
    result = get_resource_quota_impl(namespace=namespace, state=state)
    return result.model_dump()


@mcp.tool()
def describe_node(node_name: str) -> dict:
    """Return full detail for a specific cluster node.

    Args:
        node_name: Exact name of the node to describe (e.g.
            ``"worker-node-1"``).

    Returns:
        A dict with name, status, roles, conditions, capacity, allocatable,
        taints, labels, allocated_pods, and pressure_conditions fields.
        Returns an error dict when the node does not exist.
    """
    state = get_state_manager().current_state
    result = describe_node_impl(node_name=node_name, state=state)
    return result.model_dump()


@mcp.tool()
def get_deployment(
    namespace: str,
    deployment_name: str | None = None,
) -> list[dict] | dict:
    """Return summaries for Deployments in a namespace.

    Args:
        namespace: Kubernetes namespace to query.
        deployment_name: If provided, return only the named deployment.
            If omitted, return all deployments in the namespace.

    Returns:
        List of deployment summary dicts, or an error dict when the
        namespace or named deployment does not exist.
    """
    state = get_state_manager().current_state
    result = get_deployment_impl(
        namespace=namespace,
        deployment_name=deployment_name,
        state=state,
    )
    if hasattr(result, "error"):
        return result.model_dump()
    return [r.model_dump() for r in result]


@mcp.tool()
def get_service(
    namespace: str,
    service_name: str | None = None,
) -> list[dict] | dict:
    """Return summaries for Services in a namespace.

    Args:
        namespace: Kubernetes namespace to query.
        service_name: If provided, return only the named service.
            If omitted, return all services in the namespace.

    Returns:
        List of service summary dicts (including endpoint info), or an
        error dict when the namespace or service does not exist.
    """
    state = get_state_manager().current_state
    result = get_service_impl(
        namespace=namespace,
        service_name=service_name,
        state=state,
    )
    if hasattr(result, "error"):
        return result.model_dump()
    return [r.model_dump() for r in result]


@mcp.tool()
def get_configmap(namespace: str, configmap_name: str) -> dict:
    """Return the full content of a ConfigMap.

    Args:
        namespace: Namespace containing the ConfigMap.
        configmap_name: Exact name of the ConfigMap.

    Returns:
        A dict with ``name``, ``namespace``, ``data``, and ``key_count``
        fields, or an error dict when the ConfigMap does not exist.
    """
    state = get_state_manager().current_state
    result = get_configmap_impl(
        namespace=namespace,
        configmap_name=configmap_name,
        state=state,
    )
    return result.model_dump()


@mcp.tool()
def get_pvc_status(
    namespace: str,
    pvc_name: str | None = None,
) -> list[dict] | dict:
    """Return status summaries for PersistentVolumeClaims in a namespace.

    Args:
        namespace: Kubernetes namespace to query.
        pvc_name: If provided, return only the named PVC.
            If omitted, return all PVCs in the namespace.

    Returns:
        List of PVC summary dicts, or an error dict when the namespace or
        named PVC does not exist.
    """
    state = get_state_manager().current_state
    result = get_pvc_status_impl(
        namespace=namespace,
        pvc_name=pvc_name,
        state=state,
    )
    if hasattr(result, "error"):
        return result.model_dump()
    return [r.model_dump() for r in result]


@mcp.tool()
def get_ingress(
    namespace: str,
    ingress_name: str | None = None,
) -> list[dict] | dict:
    """Return summaries for Ingresses in a namespace.

    Args:
        namespace: Kubernetes namespace to query.
        ingress_name: If provided, return only the named ingress.
            If omitted, return all ingresses in the namespace.

    Returns:
        List of ingress summary dicts (rules and TLS info), or an error dict
        when the namespace or ingress does not exist.
    """
    state = get_state_manager().current_state
    result = get_ingress_impl(
        namespace=namespace,
        ingress_name=ingress_name,
        state=state,
    )
    if hasattr(result, "error"):
        return result.model_dump()
    return [r.model_dump() for r in result]


# Write tools


@mcp.tool()
def restart_pod(namespace: str, pod_name: str) -> dict:
    """Simulate restarting a pod by resetting its in-memory state.

    Mutates the in-memory cluster state:
      - Pod phase → ``"Running"``
      - Pod restart_count → 0
      - All containers: state=``"running"``, state_reason/message cleared,
        ready=``True``, restart_count reset to 0

    Args:
        namespace: Namespace containing the pod.
        pod_name: Name of the pod to restart.

    Returns:
        A dict with ``pod_name``, ``namespace``, ``new_phase``, and
        ``message`` fields, or an error dict when the pod does not exist.
    """
    state = get_state_manager().current_state
    result = restart_pod_impl(
        namespace=namespace,
        pod_name=pod_name,
        state=state,
    )
    return result.model_dump()


@mcp.tool()
def scale_deployment(
    namespace: str,
    deployment_name: str,
    replicas: int,
) -> dict:
    """Simulate scaling a deployment to the desired replica count.

    Mutates the in-memory cluster state:
      - deployment.replicas_desired/ready/available → *replicas*
      - Updates the ``Available`` condition to match.

    Args:
        namespace: Namespace containing the deployment.
        deployment_name: Name of the deployment to scale.
        replicas: Desired replica count.  Must be >= 0.

    Returns:
        A dict with ``deployment_name``, ``namespace``,
        ``previous_replicas``, ``new_replicas``, and ``message`` fields,
        or an error dict when the deployment does not exist.
    """
    state = get_state_manager().current_state
    result = scale_deployment_impl(
        namespace=namespace,
        deployment_name=deployment_name,
        replicas=replicas,
        state=state,
    )
    return result.model_dump()


@mcp.tool()
def apply_patch(
    namespace: str,
    resource_kind: str,
    resource_name: str,
    patch: dict,
) -> dict:
    """Deep-merge a patch dict into a named cluster resource.

    Supports resource kinds: pod, deployment, service, configmap, pvc,
    persistentvolumeclaim, ingress, resourcequota (case-insensitive).
    Recursion depth is capped at 3 levels.

    Args:
        namespace: Namespace containing the resource.
        resource_kind: Kind of the resource to patch (case-insensitive).
        resource_name: Exact name of the resource.
        patch: Dict of fields to apply.  Nested dicts are merged; scalar
            values overwrite.  Must be non-empty.

    Returns:
        A dict with ``resource_kind``, ``resource_name``, ``namespace``,
        ``patched_fields``, and ``message`` fields, or an error dict when
        the resource does not exist or parameters are invalid.
    """
    state = get_state_manager().current_state
    result = apply_patch_impl(
        namespace=namespace,
        resource_kind=resource_kind,
        resource_name=resource_name,
        patch=patch,
        state=state,
    )
    return result.model_dump()


# Utility tool


@mcp.tool()
def reset_cluster_state(scenario: str | None = None) -> dict:
    """Reset or replace the active cluster state.

    When *scenario* is ``None``, restores ``current_state`` to a fresh
    deepcopy of ``baseline_state``.  When *scenario* is provided, loads
    that scenario JSON file as both the new baseline and new current state.

    Args:
        scenario: Scenario name to load (e.g. ``"crashloopbackoff"``),
            or ``None`` to reset the currently loaded scenario.

    Returns:
        A dict with ``scenario`` and ``message`` fields, or an error dict
        when the scenario file cannot be found.
    """
    state_manager = get_state_manager()
    result = reset_cluster_state_impl(
        scenario=scenario,
        state_manager=state_manager,
    )
    return result.model_dump()


# Entry point

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    mcp.run()
