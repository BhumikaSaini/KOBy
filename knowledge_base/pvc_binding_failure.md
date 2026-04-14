# PVC Binding Failure

## Overview

A PersistentVolumeClaim (PVC) binding failure occurs when Kubernetes cannot bind a PVC to a PersistentVolume (PV). Any pod that mounts the PVC will remain `Pending` until the PVC transitions from `Pending` to `Bound`. PVC binding is managed by the kube-controller-manager's PersistentVolumeController.

## Symptoms

- `kubectl get pvc -n <namespace>` shows the PVC with STATUS: `Pending`
- Pods that reference the PVC stay `Pending` with events:
  - `Warning  FailedScheduling  0/N nodes are available: N pod has unbound immediate PersistentVolumeClaims`
- `kubectl describe pvc <n>` shows no `VOLUME` field and events like:
  - `no persistent volumes available for this claim and no storage class is set`
  - Or `ProvisioningFailed: failed to provision volume with StorageClass ...`
- No PV appears in `kubectl get pv` with a matching claim

## Common causes

- **No matching PV exists**: For static provisioning, no PV with matching `storageClassName`, `accessModes`, and sufficient capacity exists
- **StorageClass does not exist**: The PVC references a `storageClassName` that is not installed
- **Dynamic provisioner not running**: The storage provisioner pod (e.g. EBS CSI driver, NFS provisioner) is down or misconfigured
- **Access mode mismatch**: PVC requests `ReadWriteMany` but the only available PV supports only `ReadWriteOnce`
- **Capacity mismatch**: Available PVs have less capacity than the PVC requests
- **WaitForFirstConsumer binding mode**: `volumeBindingMode: WaitForFirstConsumer` delays binding until a pod is scheduled — correct behaviour but can look like a failure

## Diagnostic steps

1. Check PVC status and events: `kubectl describe pvc <n> -n <namespace>`
2. List available PVs: `kubectl get pv` — check STATUS, STORAGECLASS, ACCESS MODES, CAPACITY
3. Check StorageClass exists: `kubectl get storageclass`
4. Inspect provisioner pod health: `kubectl get pods -n kube-system | grep provisioner`
5. For dynamic provisioning: check provisioner logs for error details

## Resolution steps

1. **Create a matching PV** (static provisioning):
   ```yaml
   apiVersion: v1
   kind: PersistentVolume
   spec:
     capacity:
       storage: 10Gi
     accessModes:
       - ReadWriteOnce
     storageClassName: standard
     hostPath:
       path: /data/pv-001
   ```
2. **Install the StorageClass** if it is missing:
   ```bash
   kubectl apply -f https://raw.githubusercontent.com/.../storageclass.yaml
   ```
3. **Fix the provisioner**: Restart the provisioner pod; check its RBAC; verify cloud credentials
4. **Correct the PVC spec**: Adjust `accessModes` or `storage` to match available PVs
5. **For WaitForFirstConsumer**: Schedule a pod that uses the PVC — binding happens automatically once a node is selected

## Prevention

- Use dynamic provisioning with a tested StorageClass rather than manually managing PVs
- Monitor PVC binding state with alerts on `kube_persistentvolumeclaim_status_phase{phase="Pending"}`
- Validate StorageClass names in manifests using OPA/Gatekeeper or admission webhooks

## Example cluster state

```json
{
  "pvcs": [
    {
      "name": "postgres-data",
      "namespace": "database",
      "status": "Pending",
      "storage_class": "fast-ssd",
      "access_modes": ["ReadWriteOnce"],
      "capacity": "20Gi"
    }
  ],
  "storage_classes": []
}
```
