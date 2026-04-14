"""MCP tool implementation for PersistentVolumeClaim reads."""

from __future__ import annotations

from pydantic import BaseModel

from backend.mcp.cluster_state import MCPError


class PVCSummary(BaseModel):
    name: str
    namespace: str
    phase: str
    storage_class: str | None
    access_modes: list[str]
    capacity: str
    bound_pv: str | None
    conditions: list[dict]
    is_bound: bool


def get_pvc_status_impl(
    namespace: str,
    pvc_name: str | None,
    state: dict,
) -> list[PVCSummary] | MCPError:
    """Return status summaries for PVCs in *namespace*."""
    ns: dict | None = state.get("namespaces", {}).get(namespace)
    if ns is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Namespace {namespace!r} not found in cluster state.",
        )

    pvcs: dict = ns.get("pvcs", {})

    if pvc_name is not None:
        pvc = pvcs.get(pvc_name)
        if pvc is None:
            return MCPError(
                code="NOT_FOUND",
                message=f"PVC {pvc_name!r} not found in namespace {namespace!r}.",
            )
        return [_build_pvc_summary(pvc)]

    return [_build_pvc_summary(p) for p in pvcs.values()]


def _build_pvc_summary(pvc: dict) -> PVCSummary:
    phase: str = pvc.get("phase", "Unknown")
    return PVCSummary(
        name=pvc.get("name", ""),
        namespace=pvc.get("namespace", ""),
        phase=phase,
        storage_class=pvc.get("storage_class"),
        access_modes=pvc.get("access_modes", []),
        capacity=pvc.get("capacity", ""),
        bound_pv=pvc.get("bound_pv"),
        conditions=pvc.get("conditions", []),
        is_bound=(phase == "Bound"),
    )
