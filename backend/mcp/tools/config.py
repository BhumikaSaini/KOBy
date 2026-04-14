"""MCP tool implementations for ConfigMap, ResourceQuota, and Event reads."""

from __future__ import annotations

from pydantic import BaseModel

from backend.mcp.cluster_state import MCPError, _parse_quantity


class ConfigMapResult(BaseModel):
    name: str
    namespace: str
    data: dict[str, str]
    key_count: int


class QuotaSummary(BaseModel):
    name: str
    hard: dict[str, str]
    used: dict[str, str]
    at_limit: list[str]
    near_limit: list[str]


class ResourceQuotaResult(BaseModel):
    namespace: str
    has_quota: bool
    quotas: list[QuotaSummary]


class EventSummary(BaseModel):
    type: str
    reason: str
    message: str
    object: str
    count: int
    last_time: str


class EventsResult(BaseModel):
    events: list[EventSummary]
    total_count: int


def get_configmap_impl(
    namespace: str,
    configmap_name: str,
    state: dict,
) -> ConfigMapResult | MCPError:
    """Return the full content of a specific ConfigMap."""
    ns: dict | None = state.get("namespaces", {}).get(namespace)
    if ns is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Namespace {namespace!r} not found in cluster state.",
        )

    cm: dict | None = ns.get("configmaps", {}).get(configmap_name)
    if cm is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"ConfigMap {configmap_name!r} not found in namespace {namespace!r}.",
        )

    data: dict = cm.get("data", {})
    return ConfigMapResult(
        name=cm.get("name", configmap_name),
        namespace=cm.get("namespace", namespace),
        data=data,
        key_count=len(data),
    )


def get_resource_quota_impl(
    namespace: str,
    state: dict,
) -> ResourceQuotaResult | MCPError:
    """Return quota usage for all ResourceQuota objects in *namespace*."""
    ns: dict | None = state.get("namespaces", {}).get(namespace)
    if ns is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Namespace {namespace!r} not found in cluster state.",
        )

    quota_map: dict = ns.get("resource_quotas", {})
    if not quota_map:
        return ResourceQuotaResult(namespace=namespace, has_quota=False, quotas=[])

    summaries = [_build_quota_summary(q) for q in quota_map.values()]
    return ResourceQuotaResult(namespace=namespace, has_quota=True, quotas=summaries)


def get_events_impl(
    namespace: str,
    event_type: str | None,
    involved_kind: str | None,
    involved_name: str | None,
    state: dict,
) -> EventsResult | MCPError:
    """Return events from *namespace* with optional filters."""
    ns: dict | None = state.get("namespaces", {}).get(namespace)
    if ns is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Namespace {namespace!r} not found in cluster state.",
        )

    filtered: list[EventSummary] = []
    for ev in ns.get("events", []):
        involved: dict = ev.get("involved_object", {})

        if event_type is not None and ev.get("type") != event_type:
            continue
        if involved_kind is not None and involved.get("kind", "").lower() != involved_kind.lower():
            continue
        if involved_name is not None and involved.get("name") != involved_name:
            continue

        kind: str = involved.get("kind", "")
        iname: str = involved.get("name", "")
        obj_str: str = f"{kind}/{iname}" if kind or iname else ""

        filtered.append(
            EventSummary(
                type=ev.get("type", ""),
                reason=ev.get("reason", ""),
                message=ev.get("message", ""),
                object=obj_str,
                count=int(ev.get("count", 1)),
                last_time=ev.get("last_time", ""),
            )
        )

    return EventsResult(events=filtered, total_count=len(filtered))


def _build_quota_summary(quota: dict) -> QuotaSummary:
    """Compute at_limit and near_limit for a raw ResourceQuota dict."""
    hard: dict[str, str] = quota.get("hard", {})
    used: dict[str, str] = quota.get("used", {})

    at_limit: list[str] = []
    near_limit: list[str] = []

    for resource, hard_val in hard.items():
        hard_f: float = _parse_quantity(hard_val)
        if hard_f <= 0:
            continue
        ratio: float = _parse_quantity(used.get(resource, "0")) / hard_f
        if ratio >= 1.0:
            at_limit.append(resource)
            near_limit.append(resource)
        elif ratio >= 0.8:
            near_limit.append(resource)

    return QuotaSummary(
        name=quota.get("name", ""),
        hard=hard,
        used=used,
        at_limit=at_limit,
        near_limit=near_limit,
    )
