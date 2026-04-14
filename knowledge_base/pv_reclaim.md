# PV Reclaim

## Overview

PersistentVolume (PV) reclaim refers to what happens to a PV after its bound PVC is deleted. Kubernetes supports three reclaim policies: `Retain`, `Delete`, and `Recycle` (deprecated). Misconfigured reclaim policies or stuck finalizers can leave PVs in `Released` or `Failed` states, blocking storage reuse.

## Symptoms

- `kubectl get pv` shows a PV with STATUS: `Released` after its PVC was deleted
- A new PVC cannot bind to the old PV even though it matches all criteria — the PV's `claimRef` still references the deleted PVC
- `kubectl get pvc` shows PVC in `Terminating` state that will not disappear (finalizer issue)
- `kubectl get pv` shows STATUS: `Failed` for a PV that should have been auto-deleted
- Storage quota appears consumed by a PV that has no active PVC

## Common causes

- **Retain policy**: PVs with `persistentVolumeReclaimPolicy: Retain` require manual cleanup — they never return to `Available` automatically
- **claimRef not cleared**: After PVC deletion on a Retain-policy PV, the PV's `spec.claimRef` references the old PVC; new PVCs cannot claim it
- **Finalizer blocking PVC deletion**: `kubernetes.io/pvc-protection` finalizer remains if pods still mount the PVC (even in Terminating state)
- **Dynamic provisioner failure**: A PV with Delete policy fails to delete the underlying cloud storage, entering `Failed` state
- **StorageObjectInUseProtection**: Kubernetes protects PVCs in use by pods from deletion until all pods are terminated

## Diagnostic steps

1. Inspect PV state: `kubectl describe pv <n>` — check `Claim`, `Reclaim Policy`, `Status`
2. Identify the claimRef: `kubectl get pv <n> -o yaml | grep -A5 claimRef`
3. Check PVC finalizers: `kubectl get pvc <n> -n <namespace> -o yaml | grep finalizers`
4. Find pods still mounting the PVC: `kubectl get pods -n <namespace> -o json | jq '...'`
5. For Delete policy failures: check provisioner logs

## Resolution steps

1. **For Retain policy PV in Released state** — clear the claimRef:
   ```bash
   kubectl edit pv <pv-name>
   # Remove the entire spec.claimRef section
   ```
   The PV returns to `Available` and can be claimed by a new PVC.

2. **Alternatively, delete and recreate the PV**:
   ```bash
   kubectl delete pv <pv-name>
   # Recreate with same backing storage path/disk
   kubectl apply -f pv-recreated.yaml
   ```

3. **For PVC stuck in Terminating** — ensure all pods using it are deleted first:
   ```bash
   kubectl delete pod <pod> --grace-period=0 --force
   ```

4. **Remove finalizer manually** (last resort if pods are already gone):
   ```bash
   kubectl patch pvc <n> -p '{"metadata":{"finalizers":null}}' -n <namespace>
   ```

5. **Change reclaim policy** going forward:
   ```bash
   kubectl patch pv <pv-name> -p '{"spec":{"persistentVolumeReclaimPolicy":"Delete"}}'
   ```

## Prevention

- Use `Delete` reclaim policy for cloud storage where automatic cleanup is desirable
- Use `Retain` only when data must be preserved and a manual reclaim process is in place
- Document the reclaim procedure for Retain-policy PVs in runbooks
- Monitor for `Released` PVs with Prometheus alerts on `kube_persistentvolume_status_phase{phase="Released"}`

## Example cluster state

```json
{
  "pvs": [
    {
      "name": "pv-postgres-001",
      "status": "Released",
      "reclaim_policy": "Retain",
      "claim_ref": { "namespace": "database", "name": "postgres-data" },
      "capacity": "20Gi"
    }
  ]
}
```
