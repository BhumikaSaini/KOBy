"""MCP tool implementations for Deployment-level reads and writes."""

from __future__ import annotations

from pydantic import BaseModel

from backend.mcp.cluster_state import MCPError


class DeploymentSummary(BaseModel):
    name: str
    namespace: str
    replicas_desired: int
    replicas_ready: int
    replicas_available: int
    resource_limits: dict
    resource_requests: dict
    conditions: list[dict]
    is_available: bool
    unavailable_count: int


class ScaleDeploymentResult(BaseModel):
    deployment_name: str
    namespace: str
    previous_replicas: int
    new_replicas: int
    message: str


def get_deployment_impl(
    namespace: str,
    deployment_name: str | None,
    state: dict,
) -> list[DeploymentSummary] | MCPError:
    """Return summaries for deployments in *namespace*."""
    ns: dict | None = state.get("namespaces", {}).get(namespace)
    if ns is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Namespace {namespace!r} not found in cluster state.",
        )

    deployments: dict = ns.get("deployments", {})

    if deployment_name is not None:
        dep = deployments.get(deployment_name)
        if dep is None:
            return MCPError(
                code="NOT_FOUND",
                message=(
                    f"Deployment {deployment_name!r} not found "
                    f"in namespace {namespace!r}."
                ),
            )
        return [_build_deployment_summary(dep)]

    return [_build_deployment_summary(d) for d in deployments.values()]


def scale_deployment_impl(
    namespace: str,
    deployment_name: str,
    replicas: int,
    state: dict,
) -> ScaleDeploymentResult | MCPError:
    """Simulate scaling a deployment by updating replica counts in state.

    Mutates ``state`` in place. Updates the Available condition status
    to reflect the new replica count.
    """
    if replicas < 0:
        return MCPError(
            code="INVALID_PARAMS",
            message=f"Replicas must be >= 0, got {replicas}.",
        )

    ns: dict | None = state.get("namespaces", {}).get(namespace)
    if ns is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Namespace {namespace!r} not found in cluster state.",
        )

    dep: dict | None = ns.get("deployments", {}).get(deployment_name)
    if dep is None:
        return MCPError(
            code="NOT_FOUND",
            message=(
                f"Deployment {deployment_name!r} not found "
                f"in namespace {namespace!r}."
            ),
        )

    previous: int = int(dep.get("replicas_desired", 0))
    dep["replicas_desired"] = replicas
    dep["replicas_ready"] = replicas
    dep["replicas_available"] = replicas

    for condition in dep.get("conditions", []):
        if condition.get("type") == "Available":
            if replicas > 0:
                condition["status"] = "True"
                condition["reason"] = "MinimumReplicasAvailable"
                condition["message"] = "Deployment has minimum availability."
            else:
                condition["status"] = "False"
                condition["reason"] = "MinimumReplicasUnavailable"
                condition["message"] = "Scaled to zero."

    return ScaleDeploymentResult(
        deployment_name=deployment_name,
        namespace=namespace,
        previous_replicas=previous,
        new_replicas=replicas,
        message=(
            f"Deployment {deployment_name!r} in namespace {namespace!r} "
            f"scaled from {previous} → {replicas} replicas."
        ),
    )


def _build_deployment_summary(dep: dict) -> DeploymentSummary:
    desired: int = int(dep.get("replicas_desired", 0))
    available: int = int(dep.get("replicas_available", 0))
    conditions: list[dict] = dep.get("conditions", [])

    is_available: bool = any(
        c.get("type") == "Available" and c.get("status") == "True"
        for c in conditions
    )

    return DeploymentSummary(
        name=dep.get("name", ""),
        namespace=dep.get("namespace", ""),
        replicas_desired=desired,
        replicas_ready=int(dep.get("replicas_ready", 0)),
        replicas_available=available,
        resource_limits=dep.get("resource_limits", {}),
        resource_requests=dep.get("resource_requests", {}),
        conditions=conditions,
        is_available=is_available,
        unavailable_count=max(0, desired - available),
    )
