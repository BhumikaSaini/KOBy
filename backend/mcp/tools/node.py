"""MCP tool implementations for node-level cluster reads."""

from __future__ import annotations

from pydantic import BaseModel

from backend.mcp.cluster_state import MCPError


class NodeSummary(BaseModel):
    name: str
    status: str
    roles: list[str]
    cpu_capacity: str
    memory_capacity: str
    cpu_allocatable: str
    memory_allocatable: str
    taint_count: int
    condition_summary: str


class ConditionDetail(BaseModel):
    type: str
    status: str
    reason: str | None
    message: str | None


class TaintDetail(BaseModel):
    key: str
    value: str | None
    effect: str


class NodeDetail(BaseModel):
    name: str
    status: str
    roles: list[str]
    conditions: list[ConditionDetail]
    capacity: dict
    allocatable: dict
    taints: list[TaintDetail]
    labels: dict
    allocated_pods: int
    pressure_conditions: list[str]


def get_cluster_nodes_impl(state: dict) -> list[NodeSummary] | MCPError:
    """Return a summary of every node in the cluster."""
    nodes: dict = state.get("nodes", {})
    if not nodes and not state:
        return MCPError(
            code="STATE_ERROR",
            message="No scenario is loaded. Call reset_cluster_state with a scenario name first.",
        )
    return [_build_node_summary(node) for node in nodes.values()]


def describe_node_impl(node_name: str, state: dict) -> NodeDetail | MCPError:
    """Return full detail for a specific cluster node."""
    if not state:
        return MCPError(
            code="STATE_ERROR",
            message="No scenario is loaded. Call reset_cluster_state with a scenario name first.",
        )

    node: dict | None = state.get("nodes", {}).get(node_name)
    if node is None:
        available = sorted(state.get("nodes", {}).keys())
        return MCPError(
            code="NOT_FOUND",
            message=f"Node {node_name!r} not found. Available nodes: {available}",
        )

    return _build_node_detail(node)


_PRESSURE_TYPES: frozenset[str] = frozenset({"MemoryPressure", "DiskPressure", "PIDPressure"})


def _build_node_summary(node: dict) -> NodeSummary:
    conditions: list[dict] = node.get("conditions", [])
    capacity: dict = node.get("capacity", {})
    allocatable: dict = node.get("allocatable", {})

    return NodeSummary(
        name=node.get("name", ""),
        status=node.get("status", "Unknown"),
        roles=node.get("roles", []),
        cpu_capacity=capacity.get("cpu", "0"),
        memory_capacity=capacity.get("memory", "0"),
        cpu_allocatable=allocatable.get("cpu", "0"),
        memory_allocatable=allocatable.get("memory", "0"),
        taint_count=len(node.get("taints", [])),
        condition_summary=", ".join(f"{c['type']}: {c['status']}" for c in conditions) or "no conditions",
    )


def _build_node_detail(node: dict) -> NodeDetail:
    conditions: list[dict] = node.get("conditions", [])
    taints: list[dict] = node.get("taints", [])

    conds: list[ConditionDetail] = [
        ConditionDetail(
            type=c.get("type", ""),
            status=c.get("status", "Unknown"),
            reason=c.get("reason"),
            message=c.get("message"),
        )
        for c in conditions
    ]

    parsed_taints: list[TaintDetail] = [
        TaintDetail(
            key=t.get("key", ""),
            value=t.get("value"),
            effect=t.get("effect", "NoSchedule"),
        )
        for t in taints
    ]

    pressure: list[str] = [
        c["type"]
        for c in conditions
        if c.get("type") in _PRESSURE_TYPES and c.get("status") == "True"
    ]

    return NodeDetail(
        name=node.get("name", ""),
        status=node.get("status", "Unknown"),
        roles=node.get("roles", []),
        conditions=conds,
        capacity=node.get("capacity", {}),
        allocatable=node.get("allocatable", {}),
        taints=parsed_taints,
        labels=node.get("labels", {}),
        allocated_pods=int(node.get("allocated_pods", 0)),
        pressure_conditions=pressure,
    )
