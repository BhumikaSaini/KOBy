# OOMKilled

## Overview

OOMKilled (Out Of Memory Killed) occurs when the Linux kernel's Out-Of-Memory (OOM) killer terminates a container process because it has exceeded its configured memory limit. In Kubernetes, the container runtime enforces `resources.limits.memory` via Linux cgroups. Exceeding the limit causes the kernel to immediately terminate the container with exit code 137 (SIGKILL = 9, 128+9).

## Symptoms

- `kubectl describe pod <n>` → `Last State: Terminated` with `Reason: OOMKilled` and `Exit Code: 137`
- Restart count increments; pod may reach `CrashLoopBackOff` if OOMKills repeat
- Memory usage metrics from `kubectl top pod` approach or hit the configured limit
- No warning in application logs — the process is killed instantly by the kernel
- The container may run for seconds or minutes before being killed depending on memory growth rate

## Common causes

- **Limit set too low**: The application requires more memory than `resources.limits.memory` allows
- **Memory leak**: The application allocates memory without releasing it over time
- **JVM ignoring container limits**: JVM defaults to heap size based on host total RAM, not container limit; requires explicit flags
- **Traffic spike**: Sudden load increase causes legitimate memory spikes beyond the limit
- **Large dataset processing**: Batch operations loading large files or database result sets into memory
- **Off-heap memory**: Memory allocations outside the JVM heap (direct buffers, native code) not accounted for in heap limits

## Diagnostic steps

1. Confirm OOMKill: `kubectl describe pod <n>` → `Containers.<name>.Last State: Reason: OOMKilled`
2. Check current limits: `kubectl get pod <n> -o jsonpath='{.spec.containers[*].resources}'`
3. Review memory metrics: `kubectl top pod <n> -n <namespace>` (requires metrics-server)
4. Check application logs for memory-intensive operations before the kill
5. For JVM apps: look for heap dump or GC logs that indicate heap exhaustion

## Resolution steps

1. **Increase the memory limit**:
   ```yaml
   resources:
     requests:
       memory: "512Mi"
     limits:
       memory: "1Gi"
   ```
2. **For JVMs**, add explicit heap sizing to avoid using host RAM baseline:
   ```
   -XX:MaxRAMPercentage=75.0
   ```
   This caps the JVM heap at 75% of the container's memory limit.
3. **Fix memory leaks**: Profile with heap dumps (`jmap`, `pprof`, etc.) and patch the application
4. **For batch jobs**: Implement streaming/chunked processing to avoid loading full datasets into memory
5. **Set Vertical Pod Autoscaler (VPA)** in recommendation mode to get data-driven limit suggestions

## Prevention

- Always set both `requests` and `limits` for memory — never leave limits unset in production
- Monitor memory usage trends with Prometheus/Grafana alerting before limits are hit
- Use VPA in recommendation mode to right-size limits based on observed usage
- For JVM applications, always set `-XX:MaxRAMPercentage` or `-Xmx`
- Perform load testing to identify memory consumption at peak traffic before production deployment

## Example cluster state

```json
{
  "pods": [
    {
      "name": "data-processor-6f7d9-wm3xp",
      "namespace": "batch",
      "status": "CrashLoopBackOff",
      "restarts": 4,
      "containers": [
        {
          "name": "processor",
          "last_exit_code": 137,
          "last_exit_reason": "OOMKilled",
          "resources": {
            "limits": { "memory": "256Mi" },
            "requests": { "memory": "128Mi" }
          }
        }
      ]
    }
  ]
}
```
