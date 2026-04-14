# HPA Not Scaling

## Overview

The Horizontal Pod Autoscaler (HPA) automatically scales pod replicas based on observed metrics (CPU, memory, or custom metrics). When HPA cannot fetch metrics or the conditions for scaling are not met, it fails silently — the pod count stays fixed regardless of load. The most common failure is metrics-server not being installed.

## Symptoms

- `kubectl get hpa` shows `TARGETS: <unknown>/80%` — metrics cannot be fetched
- Pod count does not increase despite high CPU or memory utilisation
- `kubectl describe hpa <n>` → Events show:
  - `FailedGetResourceMetric: failed to get cpu utilization`
  - `FailedComputeMetricsReplica: failed to get scale for`
- `kubectl top pods` fails with `error: Metrics API not available`
- Workload degrades under load because additional replicas are never created

## Common causes

- **metrics-server not installed**: No metrics-server deployment exists in `kube-system`
- **metrics-server unhealthy**: Pods are running but failing their own API calls
- **No resource requests set**: HPA reports CPU as a percentage of requests; if `resources.requests.cpu` is unset, the percentage cannot be computed
- **RBAC gap**: metrics-server lacks permissions to read node metrics or aggregated API RBAC is misconfigured
- **Min == Max replicas**: HPA is configured with `minReplicas == maxReplicas`, preventing any scaling
- **PodDisruptionBudget blocks scale-down**: PDB prevents removing pods when scaling down

## Diagnostic steps

1. Check HPA status: `kubectl describe hpa <n> -n <namespace>` → `Conditions` and `Events`
2. Verify metrics-server: `kubectl get pods -n kube-system -l k8s-app=metrics-server`
3. Test metrics API: `kubectl top pods -n <namespace>`
4. Check resource requests: `kubectl get pod <n> -o jsonpath='{.spec.containers[*].resources.requests}'`
5. Verify API service: `kubectl get apiservice v1beta1.metrics.k8s.io`

## Resolution steps

1. **Install metrics-server** if not present:
   ```bash
   kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
   ```

2. **Set resource requests** on all containers the HPA targets — required for percentage-based CPU metrics:
   ```yaml
   resources:
     requests:
       cpu: "100m"
       memory: "128Mi"
   ```

3. **Fix metrics-server TLS issues** (common on kubeadm clusters):
   ```yaml
   # Add to metrics-server deployment args:
   - --kubelet-insecure-tls
   ```

4. **Verify API aggregation**:
   ```bash
   kubectl get apiservice v1beta1.metrics.k8s.io -o yaml
   # status.conditions should show Available: True
   ```

5. **Adjust HPA replica range** to allow scaling:
   ```yaml
   minReplicas: 1
   maxReplicas: 10
   ```

## Prevention

- Include metrics-server installation in cluster bootstrapping runbooks
- Always set `resources.requests` for workloads managed by HPA — enforce with LimitRange
- Test HPA in staging under load before applying to production
- Monitor HPA condition `AbleToScale` and `ScalingActive` metrics

## Example cluster state

```json
{
  "hpa": [
    {
      "name": "api-hpa",
      "namespace": "production",
      "min_replicas": 2,
      "max_replicas": 10,
      "current_replicas": 2,
      "target_cpu": "80%",
      "current_cpu": "<unknown>"
    }
  ]
}
```
