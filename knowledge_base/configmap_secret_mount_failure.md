# ConfigMap/Secret Mount Failure

## Overview

Pods can consume ConfigMaps and Secrets as environment variables or as volume mounts. When a referenced ConfigMap or Secret doesn't exist, or a specific key within it is missing, the pod cannot start. This blocks the entire pod, not just a single container, because volume mounting happens before any container is started.

## Symptoms

- Pod stuck in `ContainerCreating` state indefinitely
- `kubectl describe pod <n>` → Events show:
  - `MountVolume.SetUp failed for volume "config": configmap "my-config" not found`
  - `MountVolume.SetUp failed for volume "creds": secret "my-secret" not found`
- Pod never progresses to `Running`; `READY` column shows `0/N`
- If the missing item is an environment variable via `valueFrom`, the pod shows `CreateContainerConfigError` rather than `ContainerCreating`
- `kubectl get configmap,secret -n <namespace>` confirms the resource is absent

## Common causes

- **ConfigMap or Secret not created yet**: The resource is referenced in the pod spec but was never created in the namespace
- **Wrong namespace**: The ConfigMap or Secret exists but in a different namespace from the pod
- **Key does not exist**: A `keyToPath` or `secretKeyRef` references a key that is absent from the ConfigMap or Secret
- **optional: false (default)**: Volume mounts are not optional by default; any missing resource blocks the pod
- **Secret type mismatch**: Using a `kubernetes.io/tls` Secret type for a generic secret mount

## Diagnostic steps

1. Identify the missing resource: `kubectl describe pod <n> -n <namespace>` → `Events`
2. List existing ConfigMaps and Secrets: `kubectl get configmap,secret -n <namespace>`
3. Check the pod spec for all volume and env references: `kubectl get pod <n> -o yaml`
4. For key references: `kubectl get configmap <n> -o yaml | grep -A5 data`
5. Verify namespace consistency: ensure ConfigMap/Secret and Pod are in the same namespace

## Resolution steps

1. **Create the missing ConfigMap**:
   ```bash
   kubectl create configmap my-config --from-literal=key1=value1 -n <namespace>
   # Or from a file:
   kubectl create configmap my-config --from-file=config.yaml -n <namespace>
   ```

2. **Create the missing Secret**:
   ```bash
   kubectl create secret generic my-secret \
     --from-literal=password=mysecret -n <namespace>
   ```

3. **Add missing keys** to an existing ConfigMap:
   ```bash
   kubectl patch configmap my-config -n <namespace> \
     --patch '{"data":{"new-key":"new-value"}}'
   ```

4. **Make the volume optional** if the resource is not always required:
   ```yaml
   volumes:
     - name: optional-config
       configMap:
         name: my-config
         optional: true   # pod starts even if ConfigMap is absent
   ```

5. **For env valueFrom**, use `optional: true` on the key reference:
   ```yaml
   env:
     - name: MY_KEY
       valueFrom:
         configMapKeyRef:
           name: my-config
           key: my-key
           optional: true
   ```

## Prevention

- Deploy ConfigMaps and Secrets before the Deployments that reference them (use Helm hooks or Argo CD sync waves)
- Use `kubectl diff` to detect missing dependencies before applying a new release
- Add admission webhook policies that verify referenced ConfigMaps/Secrets exist at deploy time

## Example cluster state

```json
{
  "pods": [
    {
      "name": "api-server-5d9f-xk2pm",
      "namespace": "production",
      "status": "ContainerCreating",
      "volumes": [{ "name": "app-config", "configMap": { "name": "app-config-v2" } }]
    }
  ],
  "configmaps": [{ "name": "app-config-v1", "namespace": "production" }]
}
```
