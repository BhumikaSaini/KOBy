# NetworkPolicy Blocking

## Overview

Kubernetes NetworkPolicies are namespace-scoped firewall rules that control pod-to-pod and pod-to-external traffic. Once any NetworkPolicy selects a pod, all traffic not explicitly allowed by a rule is denied. This makes NetworkPolicy a common source of silent connectivity failures — connections time out or are refused with no application-level error.

## Symptoms

- Connection timeouts or `Connection refused` between pods that previously communicated
- Services returning `no route to host` from within the cluster
- `curl` or `wget` from inside a pod failing to reach another pod's port
- Readiness or liveness probe failures due to blocked health check ports
- Application logs show retries and connection errors with no clear reason
- Direct pod-to-pod IP connections fail but the same pod can reach external internet endpoints

## Common causes

- **Default deny policy applied**: A `deny-all` ingress or egress policy was added to the namespace without corresponding allow rules
- **Source pod not in ingress allow list**: A NetworkPolicy on the target pod has no ingress rule permitting traffic from the source pod's labels
- **Egress rule missing**: The source pod has an egress NetworkPolicy that doesn't allow traffic to the destination namespace or pod
- **Cross-namespace traffic blocked**: A namespaceSelector is not included in the ingress rule, blocking traffic from pods in other namespaces
- **Port not specified in allow rule**: The NetworkPolicy allows traffic from the correct pod but doesn't include the specific port needed

## Diagnostic steps

1. List all NetworkPolicies: `kubectl get networkpolicy -n <namespace>`
2. Inspect each policy: `kubectl describe networkpolicy <n> -n <namespace>`
3. Test connectivity from the source pod: `kubectl exec <pod> -- curl -v <target-pod-ip>:<port>`
4. Check if a deny-all policy exists: look for policies with empty `podSelector` and no `ingress`/`egress` rules
5. Use `kubectl get netpol -o yaml` to inspect selectors precisely

## Resolution steps

1. **Add an ingress rule** to allow the specific traffic:
   ```yaml
   apiVersion: networking.k8s.io/v1
   kind: NetworkPolicy
   metadata:
     name: allow-from-frontend
     namespace: backend
   spec:
     podSelector:
       matchLabels:
         app: backend-api
     ingress:
       - from:
           - podSelector:
               matchLabels:
                 app: frontend
         ports:
           - port: 8080
   ```

2. **For cross-namespace traffic**, include `namespaceSelector`:
   ```yaml
   ingress:
     - from:
         - namespaceSelector:
             matchLabels:
               kubernetes.io/metadata.name: frontend-ns
           podSelector:
             matchLabels:
               app: frontend
   ```

3. **Allow DNS traffic** if DNS resolution is also broken (port 53 UDP/TCP to kube-dns):
   ```yaml
   egress:
     - ports:
         - port: 53
           protocol: UDP
         - port: 53
           protocol: TCP
   ```

4. **Temporarily remove a NetworkPolicy** to confirm it is the cause:
   ```bash
   kubectl delete networkpolicy <n> -n <namespace>
   ```

## Prevention

- Apply NetworkPolicies incrementally — start with default-deny and add explicit allows
- Always include a DNS egress rule when adding an egress deny-all policy
- Use a CNI plugin that supports NetworkPolicy logging (Cilium, Calico) for better observability
- Test NetworkPolicy changes in a staging namespace before applying to production

## Example cluster state

```json
{
  "network_policies": [
    {
      "name": "default-deny-all",
      "namespace": "production",
      "pod_selector": {},
      "policy_types": ["Ingress", "Egress"],
      "ingress": [],
      "egress": []
    }
  ]
}
```
