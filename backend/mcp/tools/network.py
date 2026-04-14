"""MCP tool implementations for Service and Ingress reads."""

from __future__ import annotations

from pydantic import BaseModel

from backend.mcp.cluster_state import MCPError


class ServiceSummary(BaseModel):
    name: str
    namespace: str
    type: str
    cluster_ip: str
    selector: dict
    ports: list[dict]
    endpoint_count: int
    endpoints: list[str]
    has_endpoints: bool


class IngressSummary(BaseModel):
    name: str
    namespace: str
    class_name: str | None
    rule_count: int
    rules: list[dict]
    tls_enabled: bool
    tls_secrets: list[str]


def get_service_impl(
    namespace: str,
    service_name: str | None,
    state: dict,
) -> list[ServiceSummary] | MCPError:
    """Return summaries for services in *namespace*."""
    ns: dict | None = state.get("namespaces", {}).get(namespace)
    if ns is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Namespace {namespace!r} not found in cluster state.",
        )

    services: dict = ns.get("services", {})

    if service_name is not None:
        svc = services.get(service_name)
        if svc is None:
            return MCPError(
                code="NOT_FOUND",
                message=f"Service {service_name!r} not found in namespace {namespace!r}.",
            )
        return [_build_service_summary(svc)]

    return [_build_service_summary(s) for s in services.values()]


def get_ingress_impl(
    namespace: str,
    ingress_name: str | None,
    state: dict,
) -> list[IngressSummary] | MCPError:
    """Return summaries for ingresses in *namespace*."""
    ns: dict | None = state.get("namespaces", {}).get(namespace)
    if ns is None:
        return MCPError(
            code="NOT_FOUND",
            message=f"Namespace {namespace!r} not found in cluster state.",
        )

    ingresses: dict = ns.get("ingresses", {})

    if ingress_name is not None:
        ing = ingresses.get(ingress_name)
        if ing is None:
            return MCPError(
                code="NOT_FOUND",
                message=f"Ingress {ingress_name!r} not found in namespace {namespace!r}.",
            )
        return [_build_ingress_summary(ing)]

    return [_build_ingress_summary(i) for i in ingresses.values()]


def _build_service_summary(svc: dict) -> ServiceSummary:
    endpoints: list[str] = svc.get("endpoints", [])
    ep_count: int = int(svc.get("endpoint_count", len(endpoints)))
    return ServiceSummary(
        name=svc.get("name", ""),
        namespace=svc.get("namespace", ""),
        type=svc.get("type", "ClusterIP"),
        cluster_ip=svc.get("cluster_ip", ""),
        selector=svc.get("selector", {}),
        ports=svc.get("ports", []),
        endpoint_count=ep_count,
        endpoints=endpoints,
        has_endpoints=ep_count > 0,
    )


def _build_ingress_summary(ing: dict) -> IngressSummary:
    rules: list[dict] = ing.get("rules", [])
    tls_secrets: list[str] = ing.get("tls_secrets", [])
    return IngressSummary(
        name=ing.get("name", ""),
        namespace=ing.get("namespace", ""),
        class_name=ing.get("class_name"),
        rule_count=len(rules),
        rules=rules,
        tls_enabled=bool(ing.get("tls_enabled", False)),
        tls_secrets=tls_secrets,
    )
