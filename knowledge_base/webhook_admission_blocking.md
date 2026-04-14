# Webhook Admission Blocking

## Overview

Kubernetes admission webhooks intercept API requests and can mutate or validate resources before they are persisted. A `MutatingAdmissionWebhook` can modify resources; a `ValidatingAdmissionWebhook` can reject them. When a webhook's backend is unavailable or its policy logic rejects valid resources, all matching operations fail. Webhooks with `failurePolicy: Fail` are particularly dangerous — if the backend is down, all matched requests are rejected.

## Symptoms

- `kubectl apply` or `kubectl create` returns: `Error from server: admission webhook "my-webhook.example.com" denied the request: <reason>`
- All pod creation in a namespace fails after a new webhook was installed
- Previously working deployments suddenly fail with webhook denial messages
- `kubectl describe mutatingwebhookconfiguration <n>` shows the webhook targets the affected resource type
- Webhook backend pod is in `CrashLoopBackOff` or `Pending`; all `failurePolicy: Fail` webhooks on that backend reject everything
- System namespaces (`kube-system`) are accidentally targeted by the webhook, blocking system operations

## Common causes

- **Webhook backend pod down**: The service the webhook routes to has no healthy pods; `failurePolicy: Fail` rejects all matched requests
- **Expired TLS certificate**: The webhook's `caBundle` or serving certificate has expired; TLS handshake fails
- **Overly broad namespaceSelector**: The webhook matches namespaces it should not (e.g. `kube-system`)
- **Business logic rejection**: The webhook correctly enforces a policy that the resource violates (e.g. missing required labels, disallowed image registry)
- **Timeout**: The webhook backend is slow; requests exceed the webhook's timeout and `failurePolicy: Fail` rejects them
- **Missing RBAC for webhook service account**: The webhook's service account cannot read resources it needs to make decisions

## Diagnostic steps

1. Identify the webhook: `kubectl get mutatingwebhookconfigurations,validatingwebhookconfigurations`
2. Inspect the webhook configuration: `kubectl describe mutatingwebhookconfiguration <n>`
3. Check webhook backend service and pods: `kubectl get pods -n <webhook-namespace>`
4. Read webhook pod logs for rejection reasons: `kubectl logs -n <webhook-namespace> -l <webhook-label>`
5. Test with a dry run: `kubectl apply --dry-run=server -f <resource.yaml>`

## Resolution steps

1. **Bypass a broken webhook temporarily** by setting `failurePolicy: Ignore`:
   ```bash
   kubectl edit mutatingwebhookconfiguration <n>
   # Change failurePolicy: Fail → failurePolicy: Ignore
   ```

2. **Restart the webhook backend**:
   ```bash
   kubectl rollout restart deployment/<webhook-deployment> -n <webhook-namespace>
   ```

3. **Delete the webhook configuration** entirely if it must be bypassed urgently:
   ```bash
   kubectl delete mutatingwebhookconfiguration <n>
   # Reapply after fixing the backend
   ```

4. **Fix the namespaceSelector** to exclude system namespaces:
   ```yaml
   namespaceSelector:
     matchExpressions:
       - key: kubernetes.io/metadata.name
         operator: NotIn
         values: ["kube-system", "kube-public", "cert-manager"]
   ```

5. **Renew the webhook TLS certificate** (see TLS Certificate Expiry KB article):
   ```bash
   kubectl delete secret <webhook-tls-secret> -n <webhook-namespace>
   # cert-manager will re-issue; or manually recreate
   ```

6. **Fix the policy violation** that the webhook correctly rejects — e.g. add the required label:
   ```yaml
   metadata:
     labels:
       environment: production   # required by the webhook policy
   ```

## Prevention

- Always set a restrictive `namespaceSelector` to exclude `kube-system` and other system namespaces
- Use `failurePolicy: Ignore` for non-critical policy webhooks; reserve `Fail` only for security-critical enforcement
- Set `timeoutSeconds: 5` or higher; combine with backend resource limits and HPA to prevent timeout failures under load
- Add health check probes to webhook backend deployments; ensure readiness probes prevent traffic to unhealthy pods

## Example cluster state

```json
{
  "mutating_webhooks": [
    {
      "name": "policy-enforcer.example.com",
      "failure_policy": "Fail",
      "service": { "namespace": "policy-system", "name": "policy-enforcer", "port": 443 },
      "namespace_selector": {}
    }
  ],
  "pods": [
    {
      "name": "policy-enforcer-7d8c-xp2qm",
      "namespace": "policy-system",
      "status": "CrashLoopBackOff"
    }
  ]
}
```
