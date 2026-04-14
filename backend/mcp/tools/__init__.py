"""Re-exports for the mcp/tools package.

Importing from ``backend.mcp.tools`` gives access to every implementation
function and result model without needing to know which sub-module each
lives in.  ``server.py`` imports from this package exclusively, which
enforces the modularisation boundary while keeping server.py clean.

Usage::

    from backend.mcp.tools import (
        get_pod_status_impl,
        restart_pod_impl,
        get_cluster_nodes_impl,
        ...
    )
"""

from backend.mcp.tools.config import (
    ConfigMapResult,
    EventsResult,
    EventSummary,
    QuotaSummary,
    ResourceQuotaResult,
    get_configmap_impl,
    get_events_impl,
    get_resource_quota_impl,
)
from backend.mcp.tools.network import (
    IngressSummary,
    ServiceSummary,
    get_ingress_impl,
    get_service_impl,
)
from backend.mcp.tools.node import (
    ConditionDetail,
    NodeDetail,
    NodeSummary,
    TaintDetail,
    describe_node_impl,
    get_cluster_nodes_impl,
)
from backend.mcp.tools.pod import (
    ContainerSummary,
    PodLogsResult,
    PodSummary,
    RestartPodResult,
    get_pod_logs_impl,
    get_pod_status_impl,
    restart_pod_impl,
)
from backend.mcp.tools.storage import (
    PVCSummary,
    get_pvc_status_impl,
)
from backend.mcp.tools.utility import (
    ApplyPatchResult,
    ResetClusterStateResult,
    apply_patch_impl,
    reset_cluster_state_impl,
)
from backend.mcp.tools.workload import (
    DeploymentSummary,
    ScaleDeploymentResult,
    get_deployment_impl,
    scale_deployment_impl,
)

__all__ = [
    # Pod tools
    "ContainerSummary",
    "PodLogsResult",
    "PodSummary",
    "RestartPodResult",
    "get_pod_logs_impl",
    "get_pod_status_impl",
    "restart_pod_impl",
    # Node tools
    "ConditionDetail",
    "NodeDetail",
    "NodeSummary",
    "TaintDetail",
    "describe_node_impl",
    "get_cluster_nodes_impl",
    # Workload tools
    "DeploymentSummary",
    "ScaleDeploymentResult",
    "get_deployment_impl",
    "scale_deployment_impl",
    # Network tools
    "IngressSummary",
    "ServiceSummary",
    "get_ingress_impl",
    "get_service_impl",
    # Storage tools
    "PVCSummary",
    "get_pvc_status_impl",
    # Config tools
    "ConfigMapResult",
    "EventSummary",
    "EventsResult",
    "QuotaSummary",
    "ResourceQuotaResult",
    "get_configmap_impl",
    "get_events_impl",
    "get_resource_quota_impl",
    # Utility tools
    "ApplyPatchResult",
    "ResetClusterStateResult",
    "apply_patch_impl",
    "reset_cluster_state_impl",
]
