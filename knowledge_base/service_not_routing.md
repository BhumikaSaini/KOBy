# Service Not Routing

## Overview

A Kubernetes Service provides stable network access to a set of pods selected by label. When a Service has zero endpoints — or its endpoints don't match running, ready pods — traffic cannot reach the application. This is one of the most common networking issues and is almost always caused by a label selector mismatch or readiness probe failure.

## Symptoms

- The Service ClusterIP is reachable but requests return `Connection refused` or time out
- `kubectl get endpoints <service> -n <namespace>` shows `<none>` or an empty endpoint list
- `kubectl describe service <n>` shows `Endpoints: <none>`
- The service's `EXTERNAL-IP` is assigned but external traffic cannot reach pods
- LoadBalancer health checks fail because no backends are healthy

## Common causes

- **Label selector mismatch**: The service's `.spec.selector` labels don't match any pod's `.metadata.labels`
- **Pods not ready**: Pods exist but fail readiness probes; Kubernetes removes them from endpoints until they pass
- **targetPort mismatch**: The service's `targetPort` doesn't match the container port the application actually listens on
- **Wrong namespace**: Service and pods are in different namespaces; service selector only matches pods in the same namespace
- **No pods running**: The backing Deployment has zero replicas or all pods are terminating

## Diagnostic steps

1. Check endpoints: `kubectl get endpoints <service-name> -n <namespace>`
2. Inspect service selector: `kubectl describe service <n> -n <namespace>` → `Selector`
3. List pod labels: `kubectl get pods -n <namespace> --show-labels`
4. Compare selectors: ensure the service selector labels are a subset of pod labels
5. Check pod readiness: `kubectl get pods -n <namespace>` → `READY` column; `kubectl describe pod` for probe failures

## Resolution steps

1. **Fix label selector mismatch**:
   - Get service selector: `kubectl get service <n> -o jsonpath='{.spec.selector}'`
   - Get pod labels: `kubectl get pods --show-labels`
   - Patch the service selector to match pods:
     ```bash
     kubectl patch service <n> -p '{"spec":{"selector":{"app":"correct-label"}}}'
     ```

2. **Fix readiness probe** if pods exist but are not ready:
   ```yaml
   readinessProbe:
     httpGet:
       path: /healthz
       port: 8080
     initialDelaySeconds: 15
     periodSeconds: 10
   ```

3. **Fix targetPort** to match the actual application port:
   ```yaml
   ports:
     - port: 80
       targetPort: 8080   # must match containerPort in pod spec
   ```

4. **Scale up replicas** if deployment has zero pods:
   ```bash
   kubectl scale deployment <n> --replicas=2 -n <namespace>
   ```

5. **Test directly** to isolate service vs application:
   ```bash
   kubectl exec <any-pod> -- curl <pod-ip>:<containerPort>   # bypass service
   kubectl exec <any-pod> -- curl <service-clusterip>:<port> # through service
   ```

## Prevention

- Use `kubectl apply --dry-run=client` to validate service selectors before applying
- Add `kubernetes.io/component` or `app.kubernetes.io/name` labels consistently using Helm or Kustomize templates
- Monitor `kube_endpoint_address_available` metric; alert when it drops to zero for any critical service

## Example cluster state

```json
{
  "services": [
    {
      "name": "api-service",
      "namespace": "production",
      "selector": { "app": "api", "version": "v2" },
      "cluster_ip": "10.96.0.100",
      "port": 80,
      "target_port": 8080
    }
  ],
  "pods": [
    {
      "name": "api-5f8d9-kq2mn",
      "namespace": "production",
      "labels": { "app": "api", "version": "v1" },
      "status": "Running"
    }
  ]
}
```
