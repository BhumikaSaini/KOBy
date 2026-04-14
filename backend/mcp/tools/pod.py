"""MCP tool implementations for pod-related cluster reads and writes."""

from __future__ import annotations

from pydantic import BaseModel

from backend.mcp.cluster_state import MCPError


class ContainerSummary(BaseModel):
    name: str
    ready: bool
    restart_count: int
    state: str
    state_reason: str | None
    state_message: str | None


class PodSummary(BaseModel):
    name: str
    namespace: str
    phase: str
    node_name: str | None
    restart_count: int
    containers: list[ContainerSummary]


class PodLogsResult(BaseModel):
    pod_name: str
    container_name: str
    lines: list[str]
    truncated: bool


class RestartPodResult(BaseModel):
    pod_name: str
    namespace: str
    new_phase: str
    message: str


def get_pod_status_impl(
    namespace: str,
    pod_name: str | None,
    state: dict,
) -> list[PodSummary] | MCPError:
    """Return status summaries for pods in *namespace*."""
    ns: dict | None = state.get("namespaces", {}).get(namespace)
    if ns is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Namespace {namespace!r} not found in cluster state.",
        )

    pods: dict = ns.get("pods", {})

    if pod_name is not None:
        pod = pods.get(pod_name)
        if pod is None:
            return MCPError(
                code="NOT_FOUND",
                message=f"Pod {pod_name!r} not found in namespace {namespace!r}.",
            )
        return [_build_pod_summary(pod)]

    return [_build_pod_summary(p) for p in pods.values()]


def get_pod_logs_impl(
    namespace: str,
    pod_name: str,
    container_name: str | None,
    tail_lines: int,
    state: dict,
) -> PodLogsResult | MCPError:
    """Return the tail of the logs for a container in a pod."""
    ns: dict | None = state.get("namespaces", {}).get(namespace)
    if ns is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Namespace {namespace!r} not found in cluster state.",
        )

    pod: dict | None = ns.get("pods", {}).get(pod_name)
    if pod is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Pod {pod_name!r} not found in namespace {namespace!r}.",
        )

    # Resolve container name — default to first container when not specified.
    containers: list[dict] = pod.get("containers", [])
    if container_name is None:
        if not containers:
            return MCPError(
                code="NOT_FOUND",
                message=f"Pod {pod_name!r} has no containers.",
            )
        cname: str = containers[0]["name"]
    else:
        cname = container_name
        known = {c["name"] for c in containers}
        if cname not in known:
            return MCPError(
                code="NOT_FOUND",
                message=(
                    f"Container {container_name!r} not found in pod {pod_name!r}. "
                    f"Known containers: {sorted(known)}"
                ),
            )

    all_lines: list[str] = pod.get("logs", {}).get(cname, [])
    truncated: bool = len(all_lines) > tail_lines
    lines: list[str] = all_lines[-tail_lines:] if truncated else all_lines

    return PodLogsResult(
        pod_name=pod_name,
        container_name=cname,
        lines=lines,
        truncated=truncated,
    )


def restart_pod_impl(
    namespace: str,
    pod_name: str,
    state: dict,
) -> RestartPodResult | MCPError:
    """Simulate restarting a pod by resetting its in-memory state.

    Mutates ``state`` in place — resets phase, restart_count, and all
    container states to running/ready.
    """
    ns: dict | None = state.get("namespaces", {}).get(namespace)
    if ns is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Namespace {namespace!r} not found in cluster state.",
        )

    pod: dict | None = ns.get("pods", {}).get(pod_name)
    if pod is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Pod {pod_name!r} not found in namespace {namespace!r}.",
        )

    pod["phase"] = "Running"
    pod["restart_count"] = 0

    for container in pod.get("containers", []):
        container["state"] = "running"
        container["state_reason"] = None
        container["state_message"] = None
        container["ready"] = True
        container["restart_count"] = 0

    for condition in pod.get("conditions", []):
        if condition.get("type") in ("Ready", "ContainersReady"):
            condition["status"] = "True"
            condition["reason"] = None
            condition["message"] = None

    return RestartPodResult(
        pod_name=pod_name,
        namespace=namespace,
        new_phase="Running",
        message=(
            f"Pod {pod_name!r} in namespace {namespace!r} has been restarted. "
            "All containers reset to running state."
        ),
    )


def _build_pod_summary(pod: dict) -> PodSummary:
    """Construct a PodSummary from a raw pod dict."""
    containers: list[ContainerSummary] = [
        ContainerSummary(
            name=c.get("name", ""),
            ready=bool(c.get("ready", False)),
            restart_count=int(c.get("restart_count", 0)),
            state=c.get("state", "unknown"),
            state_reason=c.get("state_reason"),
            state_message=c.get("state_message"),
        )
        for c in pod.get("containers", [])
    ]
    return PodSummary(
        name=pod.get("name", ""),
        namespace=pod.get("namespace", ""),
        phase=pod.get("phase", "Unknown"),
        node_name=pod.get("node_name"),
        restart_count=int(pod.get("restart_count", 0)),
        containers=containers,
    )
