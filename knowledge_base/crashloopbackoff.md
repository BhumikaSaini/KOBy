# CrashLoopBackOff

## Overview

CrashLoopBackOff is one of the most common Kubernetes error states. It indicates that a container is repeatedly starting, crashing, and being restarted by the kubelet. Kubernetes applies an exponential back-off delay between restart attempts (10s, 20s, 40s… up to 5 minutes), which is why the state is named CrashLoopBackOff rather than simply CrashLoop.

## Symptoms

- `kubectl get pods` shows STATUS: `CrashLoopBackOff` for the affected pod
- The `RESTARTS` counter increments continuously
- The `READY` column shows `0/N` containers ready
- Events from `kubectl describe pod <name>` include: `Back-off restarting failed container`
- Container logs show application errors or missing configuration before the crash
- The pod may briefly appear in `Running` state before transitioning back to `CrashLoopBackOff`

## Common causes

- **Application error**: The process exits with a non-zero exit code due to a bug or unhandled exception
- **Missing environment variables**: Required env vars are not present, causing startup failure
- **Missing ConfigMap or Secret mount**: The app expects a mounted file that does not exist
- **Misconfigured liveness probe**: Probe fires too early (low `initialDelaySeconds`) and kills a healthy container
- **OOMKilled at startup**: The container is killed by the kernel due to exceeding its memory limit during initialisation
- **Wrong entrypoint or command**: The container `command`/`args` point to a non-existent binary or incorrect path
- **Port conflict**: The app tries to bind a port already in use on the node

## Diagnostic steps

1. Check current pod status: `kubectl get pod <name> -n <namespace>`
2. Read the latest crash logs: `kubectl logs <pod> -n <namespace> --previous`
3. Inspect container exit code and reason: `kubectl describe pod <name> -n <namespace>` → look at `Last State`
4. Check events for probe failures or OOM signals: `kubectl describe pod <name>` → `Events` section
5. Verify referenced ConfigMaps and Secrets exist: `kubectl get configmap,secret -n <namespace>`

## Resolution steps

1. **Identify the exit code** from `kubectl describe pod` → `Last State: Terminated: Exit Code`
   - Exit code 1: application error — read `--previous` logs
   - Exit code 137: OOMKilled — increase memory limit
   - Exit code 126/127: command not found — fix `command`/`args`
2. **For missing config**: Create the ConfigMap or Secret and redeploy
3. **For probe misconfiguration**: Increase `initialDelaySeconds` to match startup time; increase `failureThreshold`
4. **For memory issues**: Increase `resources.limits.memory`; add JVM heap flags if applicable
5. **Restart cleanly**: `kubectl rollout restart deployment/<name> -n <namespace>`

## Prevention

- Always set `resources.requests` and `resources.limits` to prevent OOMKill and noisy-neighbour issues
- Set `initialDelaySeconds` generously for slow-starting applications
- Use `startupProbe` for apps with variable startup time to separate startup from liveness
- Validate all required environment variables at application startup with clear error messages
- Test Docker images locally before deploying to Kubernetes

## Example cluster state

```json
{
  "pods": [
    {
      "name": "api-server-7d9f8b-xk2pm",
      "namespace": "production",
      "status": "CrashLoopBackOff",
      "restarts": 8,
      "containers": [
        {
          "name": "api",
          "image": "myrepo/api:v1.2.3",
          "last_exit_code": 1,
          "last_exit_reason": "Error"
        }
      ]
    }
  ]
}
```
