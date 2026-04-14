# DaemonSet Not Scheduled

## Overview

A DaemonSet ensures that one pod runs on every eligible node (or a subset defined by a nodeSelector). Unlike Deployments, the DaemonSet controller bypasses the default scheduler and places pods directly. When a DaemonSet pod is missing from a node that should host it, the issue is always a placement constraint mismatch — either taints, node selectors, node affinity, or the node being cordoned.

## Symptoms

- `kubectl get daemonset -n <namespace>` shows `DESIRED` count greater than `CURRENT` or `READY`
- `kubectl get pods -n <namespace> -o wide` shows no DaemonSet pod on one or more specific nodes
- `kubectl describe node <n>` shows the DaemonSet pod absent from the pod list
- No events are shown for the missing node — the DaemonSet controller simply skips it without error
- Cluster monitoring gaps appear because a log-shipper or metrics-agent DaemonSet doesn't run on all nodes

## Common causes

- **Node taint without DaemonSet toleration**: The node has a `NoSchedule` or `NoExecute` taint and the DaemonSet spec has no matching toleration
- **nodeSelector mismatch**: The DaemonSet has a `nodeSelector` that doesn't match the node's labels
- **nodeAffinity required rule**: `requiredDuringSchedulingIgnoredDuringExecution` excludes certain nodes
- **Node cordoned**: The node has `spec.unschedulable: true`; DaemonSets respect this by default unless the pod has the `node.kubernetes.io/unschedulable` toleration
- **Control plane taint**: Master/control-plane nodes have `node-role.kubernetes.io/control-plane:NoSchedule` — system DaemonSets must tolerate this

## Diagnostic steps

1. Compare desired vs current: `kubectl get daemonset <n> -n <namespace>`
2. Find which nodes are missing pods: `kubectl get pods -n <namespace> -o wide | grep <ds-name>`
3. Inspect the missing node's taints: `kubectl describe node <n> | grep -A5 Taints`
4. Check node labels: `kubectl get node <n> --show-labels`
5. Review DaemonSet spec tolerations and nodeSelector: `kubectl get daemonset <n> -n <namespace> -o yaml`

## Resolution steps

1. **Add toleration** to the DaemonSet for the node's taint:
   ```yaml
   tolerations:
     - key: "node-role.kubernetes.io/control-plane"
       operator: "Exists"
       effect: "NoSchedule"
     - key: "dedicated"
       operator: "Equal"
       value: "gpu"
       effect: "NoSchedule"
   ```

2. **Fix or remove nodeSelector** if it incorrectly excludes nodes:
   ```bash
   kubectl edit daemonset <n> -n <namespace>
   # Remove nodeSelector or correct label key/value
   ```

3. **Uncordon the node** if it was cordoned:
   ```bash
   kubectl uncordon <node-name>
   ```

4. **Add the unschedulable toleration** to run the DaemonSet on cordoned nodes (e.g. for cleanup agents):
   ```yaml
   tolerations:
     - key: "node.kubernetes.io/unschedulable"
       operator: "Exists"
       effect: "NoSchedule"
   ```

5. **Relax nodeAffinity** from `required` to `preferred` if strict node selection is unnecessary:
   ```yaml
   affinity:
     nodeAffinity:
       preferredDuringSchedulingIgnoredDuringExecution:
         - weight: 1
           preference:
             matchExpressions:
               - key: kubernetes.io/arch
                 operator: In
                 values: ["amd64"]
   ```

## Prevention

- When adding taints to nodes, audit all DaemonSets to ensure they have matching tolerations
- System-critical DaemonSets (log shippers, metrics agents) should tolerate all standard node taints
- Use `kubectl get daemonset -A` in monitoring runbooks after any node maintenance to verify coverage
- Alert when `kube_daemonset_status_desired_number_scheduled != kube_daemonset_status_current_number_scheduled`

## Example cluster state

```json
{
  "nodes": [
    {
      "name": "gpu-node-1",
      "taints": [{ "key": "nvidia.com/gpu", "effect": "NoSchedule" }],
      "labels": { "accelerator": "nvidia-tesla" }
    }
  ],
  "daemonsets": [
    {
      "name": "fluentd",
      "namespace": "logging",
      "desired": 4,
      "current": 3,
      "tolerations": []
    }
  ]
}
```
