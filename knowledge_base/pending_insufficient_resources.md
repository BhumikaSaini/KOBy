# Pending (Insufficient Resources)

## Overview

A pod in `Pending` state due to insufficient resources means the Kubernetes scheduler cannot find a node in the cluster that satisfies the pod's resource requests. The scheduler does not consider resource limits — only `resources.requests` for scheduling decisions. The pod remains Pending indefinitely until resources become available.

## Symptoms

- `kubectl get pods` shows STATUS: `Pending` with no node assigned
- `kubectl describe pod <n>` → Events section shows:
  - `Warning  FailedScheduling  0/3 nodes are available: 3 Insufficient cpu`
  - Or: `0/3 nodes are available: 3 Insufficient memory`
- `NOMINATED NODE` column shows `<none>`
- The pod has never started; no containers have been created
- Cluster-level: `kubectl top nodes` shows nodes near capacity

## Common causes

- **Cluster fully packed**: All nodes have insufficient available CPU or memory after existing pod allocations
- **Request larger than any node**: The pod's `resources.requests` exceeds the allocatable capacity of the largest node
- **ResourceQuota limit reached**: A namespace `ResourceQuota` restricts total CPU/memory requests and the quota is exhausted
- **Many small nodes**: Multiple small nodes exist but no single node has enough contiguous allocatable resources for the pod's combined request
- **Reserved system resources**: Kubernetes reserves a portion of each node for system use (kubelet, OS), reducing available allocatable capacity

## Diagnostic steps

1. Check scheduler events: `kubectl describe pod <n> -n <namespace>` → `Events`
2. View node capacity and allocatable: `kubectl describe nodes | grep -A5 "Allocated resources"`
3. Check namespace quota: `kubectl describe resourcequota -n <namespace>`
4. List current resource usage: `kubectl top nodes`
5. Find highest-resource pods: `kubectl get pods -A -o json | jq '.items[] | {name:.metadata.name, cpu:.spec.containers[].resources.requests.cpu}'`

## Resolution steps

1. **Reduce the pod's resource requests** if they are set higher than the application actually needs:
   ```yaml
   resources:
     requests:
       cpu: "100m"
       memory: "256Mi"
   ```
2. **Scale the cluster**: Add nodes to increase total allocatable capacity
3. **Evict lower-priority pods** by setting `priorityClass` appropriately so high-priority pods preempt low-priority ones
4. **Increase namespace ResourceQuota** if the quota is the constraint:
   ```bash
   kubectl edit resourcequota <quota-name> -n <namespace>
   ```
5. **Use Cluster Autoscaler** to automatically add nodes when pods are pending due to resource pressure

## Prevention

- Right-size resource requests using VPA recommendations or historical `kubectl top` data
- Configure Cluster Autoscaler or Karpenter for automatic node provisioning
- Set namespace `LimitRange` with sensible defaults so unspecified pods get reasonable requests
- Monitor cluster utilisation with alerts when allocatable capacity drops below a threshold

## Example cluster state

```json
{
  "nodes": [
    { "name": "node-1", "allocatable_cpu": "1800m", "allocated_cpu": "1750m" },
    { "name": "node-2", "allocatable_cpu": "1800m", "allocated_cpu": "1780m" }
  ],
  "pods": [
    {
      "name": "ml-worker-0",
      "namespace": "ml",
      "status": "Pending",
      "node_name": null,
      "containers": [
        { "resources": { "requests": { "cpu": "500m", "memory": "1Gi" } } }
      ]
    }
  ]
}
```
