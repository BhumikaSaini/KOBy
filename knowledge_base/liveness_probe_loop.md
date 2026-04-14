# Liveness Probe Loop

## Overview

Kubernetes liveness probes tell the kubelet whether a container is still alive and should be restarted. When a liveness probe fails repeatedly, Kubernetes kills and restarts the container. If the probe is misconfigured, it can trigger unnecessary restarts even when the application is healthy, creating a self-defeating restart loop that looks like a CrashLoopBackOff.

## Symptoms

- Pod cycling through `Running` → killed → `Running` repeatedly
- Restart count incrementing without any crash in application logs
- `kubectl describe pod <n>` → Events: `Liveness probe failed: HTTP probe failed with statuscode: 500` or `Get "http://...": dial tcp: connection refused`
- Events also show: `Killing container with id ...: container liveness probe failed, will be restarted`
- Container is killed even though application logs show normal operation
- `CrashLoopBackOff` is reached after `failureThreshold` consecutive probe failures

## Common causes

- **initialDelaySeconds too short**: The probe fires before the application has finished starting up, causing false failures
- **timeoutSeconds too low**: The probe times out under normal load because the health endpoint is slow to respond
- **Wrong path or port**: The health check endpoint path or port is incorrect; the probe always fails
- **failureThreshold: 1**: Any single probe failure immediately kills the container; no tolerance for transient errors
- **Application health endpoint bug**: The `/healthz` endpoint returns 5xx even when the app is functionally healthy
- **Liveness == readiness**: The same strict endpoint is used for both liveness and readiness, causing liveness kills for temporary slowness

## Diagnostic steps

1. Read probe config: `kubectl describe pod <n>` → `Containers.<n>.Liveness`
2. Check kill events: `kubectl describe pod <n>` → `Events` — look for `Killing` events
3. Manually test the probe endpoint from inside the container:
   ```bash
   kubectl exec <pod> -- curl -v http://localhost:<port><path>
   ```
4. Check application logs during the probe failure window: `kubectl logs <pod> --previous`
5. Monitor timing: compare `initialDelaySeconds` to actual application startup time

## Resolution steps

1. **Increase initialDelaySeconds** to account for application startup time:
   ```yaml
   livenessProbe:
     httpGet:
       path: /healthz
       port: 8080
     initialDelaySeconds: 30   # give the app 30s to start
     periodSeconds: 10
     timeoutSeconds: 5
     failureThreshold: 3
   ```

2. **Use startupProbe** for apps with variable startup times — liveness doesn't fire until startup probe passes:
   ```yaml
   startupProbe:
     httpGet:
       path: /healthz
       port: 8080
     failureThreshold: 30
     periodSeconds: 10
   ```

3. **Increase timeoutSeconds and failureThreshold** to tolerate transient slowness:
   ```yaml
   timeoutSeconds: 10
   failureThreshold: 5
   ```

4. **Separate liveness from readiness** — liveness should check only that the process is alive; readiness checks full health:
   ```yaml
   livenessProbe:
     tcpSocket:
       port: 8080        # simple TCP check — is the process listening?
   readinessProbe:
     httpGet:
       path: /ready      # full health check with dependencies
       port: 8080
   ```

5. **Fix the health endpoint** if it returns incorrect status codes under normal operation

## Prevention

- Document expected startup time in the Deployment; set `initialDelaySeconds` ≥ p95 startup time
- Use `startupProbe` as the standard pattern for any application with > 5s startup
- Test probe configuration during load testing — probes should pass under peak traffic
- Separate liveness (is the process alive?) from readiness (can it serve traffic?)

## Example cluster state

```json
{
  "pods": [
    {
      "name": "web-6f7d-mn3xp",
      "namespace": "production",
      "restarts": 14,
      "status": "CrashLoopBackOff",
      "liveness_probe": {
        "http_get": { "path": "/health", "port": 8080 },
        "initial_delay_seconds": 2,
        "failure_threshold": 1
      }
    }
  ]
}
```
