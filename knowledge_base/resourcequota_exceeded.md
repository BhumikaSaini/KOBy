# ResourceQuota Exceeded

## Overview

A `ResourceQuota` object limits the total resource consumption in a namespace — CPU, memory, object counts (pods, services, secrets), and more. When a namespace's usage reaches a quota limit, any new object creation that would exceed the limit is rejected with a `Forbidden` error. This is an intentional multi-tenancy control mechanism, but misconfigured quotas block legitimate workloads.

## Symptoms

- `kubectl apply` fails: `Error from server (Forbidden): error when creating "...": pods "my-pod" is forbidden: exceeded quota`
- Deployments cannot scale up: `kubectl describe replicaset <n>` → Events show `FailedCreate: exceeded quota`
- `kubectl describe resourcequota <n> -n <namespace>` shows `Used` equal to `Hard` for the relevant resource
- New Services, Secrets, or ConfigMaps cannot be created — object count quotas are hit
- Existing workloads are unaffected; only new creations and scale-ups fail

## Common causes

- **Total resource requests hit the limit**: The sum of all pod `resources.requests.cpu` or `resources.requests.memory` in the namespace reaches the quota
- **Object count limit reached**: Too many Pods, Services, or Secrets have been created
- **High resource requests per pod**: Individual pods request much more than they use, consuming quota faster than necessary
- **Stale resources consuming quota**: Completed Jobs, old ReplicaSets, or orphaned pods hold quota without providing value
- **No LimitRange**: Without a `LimitRange`, pods without explicit requests use no quota (pre-1.24) or default to zero CPU/memory requests, making quota accounting unreliable

## Diagnostic steps

1. Check quota usage: `kubectl describe resourcequota -n <namespace>`
2. Find highest-resource pods: `kubectl get pods -n <namespace> -o json | jq '.items[] | {name:.metadata.name, cpu:.spec.containers[].resources.requests.cpu}'`
3. List all resources consuming quota: `kubectl get pods,jobs,replicasets -n <namespace>`
4. Identify stale objects: `kubectl get pods -n <namespace> | grep -E 'Completed|Evicted'`
5. Check LimitRange: `kubectl get limitrange -n <namespace>`

## Resolution steps

1. **Increase quota limits** if the namespace legitimately needs more resources:
   ```bash
   kubectl edit resourcequota <quota-name> -n <namespace>
   # Increase the relevant hard limit
   ```

2. **Delete stale resources** to free quota:
   ```bash
   kubectl delete pods --field-selector=status.phase=Succeeded -n <namespace>
   kubectl delete pods --field-selector=status.phase=Failed -n <namespace>
   ```

3. **Reduce resource requests** on pods that over-request:
   ```yaml
   resources:
     requests:
       cpu: "50m"      # down from 500m if actual usage is low
       memory: "64Mi"  # right-size based on kubectl top
   ```

4. **Set a LimitRange** to enforce default requests and prevent zero-request pods from bypassing quota accounting:
   ```yaml
   apiVersion: v1
   kind: LimitRange
   spec:
     limits:
       - type: Container
         default:
           cpu: "200m"
           memory: "256Mi"
         defaultRequest:
           cpu: "100m"
           memory: "128Mi"
   ```

5. **Clean up old ReplicaSets** from rolling deployments:
   ```bash
   kubectl get rs -n <namespace> | awk '$2==0 {print $1}' | xargs kubectl delete rs -n <namespace>
   ```

## Prevention

- Set LimitRange alongside ResourceQuota to ensure all pods have explicit requests
- Monitor quota usage with alerts when `Used / Hard > 80%`
- Use VPA to right-size requests, keeping quota consumption accurate
- Include quota cleanup in deployment pipelines (delete old ReplicaSets, completed Jobs)

## Example cluster state

```json
{
  "resource_quotas": [
    {
      "name": "production-quota",
      "namespace": "production",
      "hard": { "requests.cpu": "4", "requests.memory": "8Gi", "pods": "20" },
      "used": { "requests.cpu": "4", "requests.memory": "7.5Gi", "pods": "19" }
    }
  ]
}
```
