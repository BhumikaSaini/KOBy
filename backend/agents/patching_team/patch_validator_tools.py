"""MCP read tool wrappers for the Patch Validator agent.

Defines thin LangChain ``BaseTool`` subclasses that delegate to
``get_mcp_client().call_tool()`` internally.  This keeps the agents/ layer
isolated from mcp/tools/ per the module dependency rules.

All 11 MCP read tools are wrapped:
  get_cluster_nodes, get_pod_status, get_pod_logs, get_events,
  get_resource_quota, describe_node, get_deployment, get_service,
  get_configmap, get_pvc_status, get_ingress

Imported by ``patch_validator.py`` only.

Allowed imports: models/, mcp/client, config/
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional, Type

from langchain_core.callbacks import CallbackManagerForToolRun
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field

from backend.mcp.client import MCPSubprocessError, get_mcp_client

logger = logging.getLogger(__name__)


# Input schemas


class _NoParamsInput(BaseModel):
    """Input schema for tools that take no parameters."""


class _NamespaceInput(BaseModel):
    namespace: str = Field(default="default", description="Kubernetes namespace.")


class _PodStatusInput(BaseModel):
    namespace: str = Field(default="default", description="Kubernetes namespace.")
    pod_name: Optional[str] = Field(default=None, description="Pod name (None=all in ns).")


class _PodLogsInput(BaseModel):
    namespace: str = Field(default="default", description="Kubernetes namespace.")
    pod_name: str = Field(..., description="Pod name.")
    container_name: Optional[str] = Field(default=None, description="Container name.")
    tail_lines: int = Field(default=50, description="Number of log lines to return.")


class _GetEventsInput(BaseModel):
    namespace: str = Field(default="default", description="Kubernetes namespace.")
    event_type: Optional[str] = Field(default=None, description="Event type filter.")
    involved_kind: Optional[str] = Field(default=None, description="Resource kind filter.")
    involved_name: Optional[str] = Field(default=None, description="Resource name filter.")


class _DescribeNodeInput(BaseModel):
    node_name: str = Field(..., description="Name of the Kubernetes node.")


class _DeploymentInput(BaseModel):
    namespace: str = Field(default="default", description="Kubernetes namespace.")
    deployment_name: Optional[str] = Field(default=None, description="Deployment name.")


class _ServiceInput(BaseModel):
    namespace: str = Field(default="default", description="Kubernetes namespace.")
    service_name: Optional[str] = Field(default=None, description="Service name.")


class _ConfigMapInput(BaseModel):
    namespace: str = Field(default="default", description="Kubernetes namespace.")
    configmap_name: str = Field(..., description="ConfigMap name.")


class _PVCInput(BaseModel):
    namespace: str = Field(default="default", description="Kubernetes namespace.")
    pvc_name: Optional[str] = Field(default=None, description="PVC name.")


class _IngressInput(BaseModel):
    namespace: str = Field(default="default", description="Kubernetes namespace.")
    ingress_name: Optional[str] = Field(default=None, description="Ingress name.")


# Base wrapper


class _MCPReadTool(BaseTool):
    """Base class for MCP read tool wrappers.

    Delegates all execution to ``get_mcp_client().call_tool()``.

    Attributes:
        mcp_tool_name: Exact MCP tool name to call on the server.
    """

    mcp_tool_name: str

    def _run(
        self,
        *args: Any,
        run_manager: Optional[CallbackManagerForToolRun] = None,
        **kwargs: Any,
    ) -> str:
        """Sync stub — all real calls go through ``_arun``."""
        raise NotImplementedError("Use _arun for async MCP calls.")

    async def _arun(
        self,
        *args: Any,
        run_manager: Optional[CallbackManagerForToolRun] = None,
        **kwargs: Any,
    ) -> str:
        """Call the MCP server and return a JSON string result.

        Args:
            **kwargs: Tool parameters parsed by LangChain from the LLM tool call.

        Returns:
            JSON-serialised result string.
        """
        params = {k: v for k, v in kwargs.items() if v is not None}
        try:
            result = await get_mcp_client().call_tool(self.mcp_tool_name, params)
            return json.dumps(result, default=str)
        except MCPSubprocessError as exc:
            logger.warning("Patch Validator MCP tool %r failed: %s", self.mcp_tool_name, exc)
            return json.dumps({"error": True, "code": "MCP_ERROR", "message": str(exc)})


# Concrete tool wrappers


class GetClusterNodesTool(_MCPReadTool):
    """Return all cluster nodes with their Ready status and capacity."""

    name: str = "get_cluster_nodes"
    description: str = (
        "Returns all Kubernetes nodes: name, status, roles, CPU/memory capacity, "
        "allocatable resources, taint count, and a condition summary."
    )
    mcp_tool_name: str = "get_cluster_nodes"
    args_schema: Type[BaseModel] = _NoParamsInput


class GetPodStatusTool(_MCPReadTool):
    """Return pod phase, conditions, and container states."""

    name: str = "get_pod_status"
    description: str = (
        "Returns pod(s) status: phase, node, restart count, container states "
        "(running/waiting/terminated), state_reason, state_message. "
        "Pass pod_name to query a single pod."
    )
    mcp_tool_name: str = "get_pod_status"
    args_schema: Type[BaseModel] = _PodStatusInput


class GetPodLogsTool(_MCPReadTool):
    """Return recent log lines from a container."""

    name: str = "get_pod_logs"
    description: str = (
        "Returns the last N log lines for a container. "
        "Use to check for crash errors or application-level failures."
    )
    mcp_tool_name: str = "get_pod_logs"
    args_schema: Type[BaseModel] = _PodLogsInput


class GetEventsTool(_MCPReadTool):
    """Return Kubernetes events for a namespace or resource."""

    name: str = "get_events"
    description: str = (
        "Returns Kubernetes events filtered by namespace, event type, resource kind, "
        "or resource name. Use to detect ongoing Warning events after a patch."
    )
    mcp_tool_name: str = "get_events"
    args_schema: Type[BaseModel] = _GetEventsInput


class GetResourceQuotaTool(_MCPReadTool):
    """Return namespace resource quota limits and usage."""

    name: str = "get_resource_quota"
    description: str = (
        "Returns namespace-level ResourceQuota limits and current usage. "
        "Highlights resources at or near their limit."
    )
    mcp_tool_name: str = "get_resource_quota"
    args_schema: Type[BaseModel] = _NamespaceInput


class DescribeNodeTool(_MCPReadTool):
    """Return detailed node information including pressure conditions."""

    name: str = "describe_node"
    description: str = (
        "Returns detailed node info: conditions, capacity, allocatable resources, "
        "taints, labels, and pressure conditions (DiskPressure, MemoryPressure)."
    )
    mcp_tool_name: str = "describe_node"
    args_schema: Type[BaseModel] = _DescribeNodeInput


class GetDeploymentTool(_MCPReadTool):
    """Return deployment replica counts and conditions."""

    name: str = "get_deployment"
    description: str = (
        "Returns Deployment(s) status: desired/ready/available replicas, "
        "resource limits/requests, conditions, and unavailable count."
    )
    mcp_tool_name: str = "get_deployment"
    args_schema: Type[BaseModel] = _DeploymentInput


class GetServiceTool(_MCPReadTool):
    """Return service spec, selector, and endpoint information."""

    name: str = "get_service"
    description: str = (
        "Returns Service(s) details: type, ClusterIP, selector, ports, "
        "endpoint count, and whether the service has active endpoints."
    )
    mcp_tool_name: str = "get_service"
    args_schema: Type[BaseModel] = _ServiceInput


class GetConfigMapTool(_MCPReadTool):
    """Return ConfigMap keys and values."""

    name: str = "get_configmap"
    description: str = (
        "Returns a ConfigMap's data keys and values. "
        "Use to verify a ConfigMap was created or updated correctly."
    )
    mcp_tool_name: str = "get_configmap"
    args_schema: Type[BaseModel] = _ConfigMapInput


class GetPVCStatusTool(_MCPReadTool):
    """Return PVC phase and binding status."""

    name: str = "get_pvc_status"
    description: str = (
        "Returns PVC(s) status: phase (Pending/Bound/Lost), storage class, "
        "access modes, capacity, and bound PV name."
    )
    mcp_tool_name: str = "get_pvc_status"
    args_schema: Type[BaseModel] = _PVCInput


class GetIngressTool(_MCPReadTool):
    """Return Ingress rules and TLS configuration."""

    name: str = "get_ingress"
    description: str = (
        "Returns Ingress resources: class name, rule count, rules, "
        "TLS status, and TLS secret names."
    )
    mcp_tool_name: str = "get_ingress"
    args_schema: Type[BaseModel] = _IngressInput


# Factory


def build_mcp_read_tools() -> list[BaseTool]:
    """Instantiate all 11 MCP read tool wrappers for the Patch Validator.

    Returns:
        List of ``BaseTool`` instances ready to bind to a ReAct agent.
    """
    return [
        GetClusterNodesTool(),
        GetPodStatusTool(),
        GetPodLogsTool(),
        GetEventsTool(),
        GetResourceQuotaTool(),
        DescribeNodeTool(),
        GetDeploymentTool(),
        GetServiceTool(),
        GetConfigMapTool(),
        GetPVCStatusTool(),
        GetIngressTool(),
    ]
