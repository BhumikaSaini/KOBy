# StatefulSet Stalling

## Overview

StatefulSets deploy pods in strict ordinal order (pod-0, pod-1, pod-2…) and will not create the next pod until the current ordinal's pod is `Running` and `Ready`. This ordered deployment is a feature — it ensures data consistency for stateful workloads — but it means a single unhealthy pod at ordinal N blocks all pods at ordinals N+1 and above. The StatefulSet appears to stall.

## Symptoms

- `kubectl get statefulset <n>` shows `READY: N/M` where N < M and the count does not increase
- `kubectl get pods -l app=<n>` shows pods up to ordinal N-1 running, while pod-N is stuck in `Pending`, `ContainerCreating`, or `CrashLoopBackOff`
- Higher-ordinal pods (N+1, N+2…) do not exist yet — they are waiting for pod-N to become Ready
- `kubectl describe statefulset <n>` shows the message: `create Pod <n>-1 in StatefulSet <n> failed`
- The stall is always at a single ordinal; the issue is localized to that pod

## Common causes

- **PVC binding failure for the ordinal**: The `volumeClaimTemplate` for pod-N cannot provision a PV — the StorageClass is missing, the provisioner is down, or no capacity is available
- **Application crash at startup**: Pod-N enters `CrashLoopBackOff` due to a bug, missing config, or connection failure to a dependency (e.g. pod-0 database)
- **Insufficient cluster resources**: The node has no capacity to schedule pod-N (CPU/memory)
- **Invalid volumeClaimTemplate**: A StorageClass name typo in the template causes all PVCs for that ordinal to fail
- **updateStrategy blocking**: During a rolling update, `maxUnavailable: 0` (the default for StatefulSets) means a single unhealthy pod completely blocks the rollout

## Diagnostic steps

1. Identify the blocking ordinal: `kubectl get pods -l app=<statefulset-name> -n <namespace>`
2. Describe the blocking pod: `kubectl describe pod <n>-N -n <namespace>`
3. Check PVC status for that ordinal: `kubectl get pvc -n <namespace> | grep <n>-N`
4. Read pod logs: `kubectl logs <n>-N -n <namespace> --previous`
5. For update stalls: `kubectl describe statefulset <n>` → check `updateRevision` vs `currentRevision`

## Resolution steps

1. **Fix PVC binding** (see PVC Binding Failure KB article for full detail):
   ```bash
   kubectl describe pvc <pvc-name> -n <namespace>   # identify provisioning error
   kubectl get storageclass   # verify StorageClass exists
   ```

2. **Fix the crashing pod** by addressing the root cause (misconfiguration, missing secret, etc.):
   ```bash
   kubectl logs <n>-N -n <namespace> --previous   # read crash reason
   ```

3. **Delete the stuck pod** to trigger a fresh creation attempt:
   ```bash
   kubectl delete pod <statefulset-name>-N -n <namespace>
   ```

4. **Roll back a stalled update** to restore the previous stable configuration:
   ```bash
   kubectl rollout undo statefulset <n> -n <namespace>
   ```

5. **Patch updateStrategy** to allow partial unavailability during updates:
   ```yaml
   updateStrategy:
     type: RollingUpdate
     rollingUpdate:
       maxUnavailable: 1
   ```

6. **Scale down** past the stuck ordinal and re-scale up after fixing the root cause:
   ```bash
   kubectl scale statefulset <n> --replicas=N -n <namespace>
   ```

## Prevention

- Test StorageClass provisioning before deploying StatefulSets in a new cluster or namespace
- Set `podManagementPolicy: Parallel` for StatefulSets that don't require strict ordering (reduces blast radius of a stuck ordinal)
- Use `minReadySeconds` on StatefulSets (k8s 1.22+) to validate stability before proceeding to next ordinal
- Monitor `kube_statefulset_replicas != kube_statefulset_status_replicas_ready` with alerting

## Example cluster state

```json
{
  "statefulsets": [
    {
      "name": "postgres",
      "namespace": "database",
      "desired_replicas": 3,
      "ready_replicas": 1
    }
  ],
  "pods": [
    { "name": "postgres-0", "status": "Running" },
    { "name": "postgres-1", "status": "Pending" }
  ],
  "pvcs": [
    { "name": "data-postgres-1", "namespace": "database", "status": "Pending" }
  ]
}
```
