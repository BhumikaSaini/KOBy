# Pending (Node Selector/Taints)

## Overview

When a pod is `Pending` due to node selector or taint/toleration mismatches, the Kubernetes scheduler cannot place the pod on any node because no node satisfies the pod's placement constraints. Unlike resource-based Pending, the cluster may have plenty of free capacity — the pod simply has no eligible nodes.

## Symptoms

- `kubectl get pods` shows STATUS: `Pending` indefinitely
- `kubectl describe pod <n>` → Events:
  - `Warning  FailedScheduling  0/N nodes are available: N node(s) didn't match Pod's node affinity/selector`
  - Or: `N node(s) had untolerated taint {key: value}`
- The pod has a `nodeSelector`, `nodeAffinity`, or no `tolerations` for existing taints
- Nodes may show as Ready with available capacity in `kubectl top nodes`

## Common causes

- **nodeSelector label not present**: The pod's `nodeSelector` requires a label no node has
- **nodeAffinity too restrictive**: `requiredDuringSchedulingIgnoredDuringExecution` rules exclude all nodes
- **Node taint without toleration**: Nodes have `NoSchedule` or `NoExecute` taints and the pod lacks matching tolerations
- **Dedicated node pool**: Cluster uses tainted node pools (e.g. GPU nodes) without matching tolerations on general workloads
- **nodeSelector typo**: Label key or value mis-typed, matching nothing

## Diagnostic steps

1. Read scheduling failure reason: `kubectl describe pod <n>` → Events
2. List all node labels: `kubectl get nodes --show-labels`
3. List all node taints: `kubectl describe nodes | grep -A3 Taints`
4. Inspect pod placement constraints: `kubectl get pod <n> -o yaml | grep -A10 nodeSelector`
5. Test scheduling: `kubectl explain pod.spec.affinity`

## Resolution steps

1. **Fix nodeSelector** — verify the label key/value matches exactly:
   ```bash
   kubectl get nodes -l disk=ssd   # test if any node matches
   kubectl label node <node-name> disk=ssd   # add label if missing
   ```
2. **Add a toleration** for node taints:
   ```yaml
   tolerations:
     - key: "dedicated"
       operator: "Equal"
       value: "gpu"
       effect: "NoSchedule"
   ```
3. **Relax nodeAffinity** from `required` to `preferred` if strict placement is not mandatory:
   ```yaml
   preferredDuringSchedulingIgnoredDuringExecution
   ```
4. **Uncordon a cordoned node**: `kubectl uncordon <node-name>`
5. **Remove the nodeSelector** entirely if placement constraints are unnecessary for the workload

## Prevention

- Document node label taxonomy and taint conventions in a cluster runbook
- Use `requiredDuringScheduling` only for truly hard placement requirements; prefer `preferredDuringScheduling` for soft preferences
- Validate pod specs with admission webhooks or OPA/Gatekeeper policies that catch selector mismatches at deploy time
- Add standard tolerations to DaemonSets for all node taints

## Example cluster state

```json
{
  "nodes": [
    {
      "name": "node-1",
      "labels": { "kubernetes.io/os": "linux" },
      "taints": [{ "key": "dedicated", "value": "gpu", "effect": "NoSchedule" }]
    }
  ],
  "pods": [
    {
      "name": "web-app-5d7f9-kp2qn",
      "namespace": "default",
      "status": "Pending",
      "node_name": null,
      "spec": {
        "nodeSelector": { "disk": "ssd" }
      }
    }
  ]
}
```
