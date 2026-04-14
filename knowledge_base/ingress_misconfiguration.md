# Ingress Misconfiguration

## Overview

A Kubernetes Ingress resource configures HTTP/HTTPS routing rules to back-end Services. An Ingress only works if an Ingress controller is installed and the Ingress spec is correctly formed. Misconfigurations range from wrong Service names to incorrect TLS setup and are a very common source of 404/502 responses on externally exposed workloads.

## Symptoms

- HTTP 404 responses from the Ingress address despite the back-end Service being healthy
- HTTP 502 or `Bad Gateway` responses from the Ingress controller
- TLS handshake failures or expired certificate warnings in browsers
- `kubectl get ingress <n>` shows no value in the `ADDRESS` column
- `kubectl describe ingress <n>` shows no events or shows events like `service "my-ns/my-svc" not found`
- Ingress controller pod logs show backend is not available or upstream not found

## Common causes

- **ingressClassName mismatch**: The `spec.ingressClassName` field does not match any installed `IngressClass`
- **Backend Service does not exist**: The `spec.rules[].http.paths[].backend.service.name` refers to a non-existent Service
- **Wrong backend port**: Service exists but the `port.number` in the Ingress doesn't match the Service port
- **TLS Secret missing or in wrong namespace**: TLS Secret must be in the same namespace as the Ingress
- **Missing annotations**: The Ingress controller requires specific annotations (e.g. `nginx.ingress.kubernetes.io/rewrite-target`) and they are absent
- **pathType mismatch**: `pathType: Exact` vs `pathType: Prefix` causes routes to not match incoming request paths

## Diagnostic steps

1. Describe the Ingress: `kubectl describe ingress <n> -n <namespace>` → check Events
2. Verify IngressClass exists: `kubectl get ingressclass`
3. Confirm backend Service: `kubectl get service <backend-svc> -n <namespace>`
4. Check TLS Secret: `kubectl get secret <tls-secret> -n <namespace>`
5. Inspect controller logs: `kubectl logs -n ingress-nginx -l app.kubernetes.io/name=ingress-nginx`

## Resolution steps

1. **Set correct ingressClassName**:
   ```yaml
   spec:
     ingressClassName: nginx   # must match: kubectl get ingressclass
   ```

2. **Fix backend Service reference** — ensure name and port match:
   ```yaml
   backend:
     service:
       name: my-api-service    # must exist in same namespace
       port:
         number: 80            # must match service port
   ```

3. **Create the TLS Secret** in the same namespace:
   ```bash
   kubectl create secret tls my-tls --cert=cert.pem --key=key.pem -n <namespace>
   ```

4. **Fix path type**:
   ```yaml
   pathType: Prefix   # use Prefix for path-based routing like /api/
   ```

5. **Add required annotations** for your controller:
   ```yaml
   annotations:
     nginx.ingress.kubernetes.io/rewrite-target: /
   ```

## Prevention

- Validate Ingress manifests with `kubectl apply --dry-run=server` to catch missing Services before apply
- Use Helm charts that generate Ingress resources alongside their Service, keeping them in sync
- Monitor the Ingress ADDRESS field — alert when it is empty for more than 5 minutes

## Example cluster state

```json
{
  "ingresses": [
    {
      "name": "api-ingress",
      "namespace": "production",
      "ingress_class": "traefik",
      "address": "",
      "rules": [
        { "host": "api.example.com", "backend_service": "api-svc", "backend_port": 80 }
      ]
    }
  ],
  "ingress_classes": [{ "name": "nginx" }]
}
```
