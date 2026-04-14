# Namespace Stuck Terminating

## Overview

When a Kubernetes namespace is deleted, the API server sets a `deletionTimestamp` and begins removing all resources within it. If any resource has a finalizer that is never cleared — because the responsible controller is gone or the API service is unavailable — the namespace hangs in `Terminating` state indefinitely. The namespace and all its remaining resources are invisible to most operations but still consume API server memory.

## Symptoms

- `kubectl get namespace` shows the namespace with STATUS: `Terminating` for more than a few minutes
- `kubectl delete namespace <n>` completes without error but the namespace never disappears
- Resources within the namespace cannot be deleted or re-created
- `kubectl get namespace <n> -o yaml` shows `status.phase: Terminating` and a non-empty `spec.finalizers` list or resources with finalizers in `metadata.finalizers`
- Custom resources (CRDs) within the namespace are stuck with finalizers

## Common causes

- **Orphaned finalizer from deleted controller**: A custom controller registered a finalizer on resources but was deleted before clearing them
- **CRD deleted before CRs**: The CRD was removed from the cluster but Custom Resources (CRs) using that CRD still exist in the namespace with finalizers
- **Unavailable API service**: An aggregated API server (e.g. metrics-server, custom API) is unreachable; Kubernetes cannot delete resources served by that API
- **Stuck PVC with protection finalizer**: `kubernetes.io/pvc-protection` finalizer on a PVC that still has pods referencing it (even in Terminating state)
- **Webhook blocking deletion**: A validating webhook that targets all resources prevents the deletion API calls

## Diagnostic steps

1. Inspect namespace status and finalizers:
   ```bash
   kubectl get namespace <n> -o yaml
   ```
2. Find resources with finalizers:
   ```bash
   kubectl api-resources --verbs=list --namespaced -o name | \
     xargs -I{} kubectl get {} -n <n> -o json 2>/dev/null | \
     jq '.items[] | select(.metadata.finalizers != null) | {kind:.kind, name:.metadata.name, finalizers:.metadata.finalizers}'
   ```
3. Check for unavailable API services:
   ```bash
   kubectl get apiservice | grep False
   ```
4. Look for stuck pods holding PVC protection finalizers:
   ```bash
   kubectl get pods -n <n> --all
   ```

## Resolution steps

1. **Delete all resources in the namespace first**:
   ```bash
   kubectl delete all --all -n <n>
   kubectl delete pvc,configmap,secret --all -n <n>
   ```

2. **Remove finalizers from stuck custom resources**:
   ```bash
   kubectl patch <resource-type> <name> -n <n> \
     -p '{"metadata":{"finalizers":[]}}' --type=merge
   ```

3. **Remove the namespace finalizer** via the Kubernetes API (the most reliable method):
   ```bash
   # Export namespace JSON, remove spec.finalizers, PUT back
   kubectl get namespace <n> -o json > /tmp/ns.json
   # Edit /tmp/ns.json: set "spec": {"finalizers": []}
   kubectl proxy &
   curl -k -H "Content-Type: application/json" -X PUT \
     --data-binary @/tmp/ns.json \
     http://127.0.0.1:8001/api/v1/namespaces/<n>/finalize
   ```

4. **Fix unavailable API services** that are blocking deletion:
   ```bash
   kubectl delete apiservice <failing-service>
   ```

5. **Force-delete stuck pods**:
   ```bash
   kubectl delete pod <pod> -n <n> --grace-period=0 --force
   ```

## Prevention

- Always delete CRs before deleting their CRD or the controller that manages them
- Ensure controller deployments include logic to remove their finalizers on shutdown
- Use `kubectl delete namespace` with `--wait=false` in CI and poll status separately to detect hangs early
- Monitor for namespaces in Terminating state for > 5 minutes with Prometheus alerts

## Example cluster state

```json
{
  "namespaces": [
    {
      "name": "old-project",
      "status": "Terminating",
      "deletion_timestamp": "2024-03-01T10:00:00Z",
      "finalizers": ["controller.example.com/cleanup"]
    }
  ]
}
```
