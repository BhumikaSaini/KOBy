# RBAC Denied

## Overview

Kubernetes Role-Based Access Control (RBAC) controls what API operations each identity (user, group, or ServiceAccount) can perform. RBAC denial errors occur when a pod's ServiceAccount, a user, or a controller attempts an API operation it is not authorized to perform. All denied actions are logged by the API server and can be traced to a missing Role or RoleBinding.

## Symptoms

- Pod logs contain: `User "system:serviceaccount:<ns>:<sa>" cannot get resource "<resource>" in API group "" in the namespace "<ns>"` or `Forbidden`
- Pods enter `CrashLoopBackOff` because startup code tries a forbidden API call
- `kubectl` commands from CI/CD pipelines return `Error from server (Forbidden)`
- Kubernetes controllers fail to list/watch resources they need, halting reconciliation
- Admission webhooks return `Forbidden` when trying to read Secrets or ConfigMaps

## Common causes

- **No RoleBinding exists**: The ServiceAccount has no Role or ClusterRole bound to it
- **Wrong namespace**: A RoleBinding grants access in namespace A but the resource is in namespace B
- **Missing verb**: The Role grants `get` but the code needs `list` or `watch`
- **Wrong ServiceAccount name**: Pod uses a different ServiceAccount than the one with the RoleBinding
- **ClusterRole needed**: The resource is cluster-scoped (Nodes, PVs) but only a namespaced Role is bound

## Diagnostic steps

1. Identify ServiceAccount: `kubectl get pod <n> -o jsonpath='{.spec.serviceAccountName}'`
2. Test specific permission: `kubectl auth can-i get pods --as=system:serviceaccount:<ns>:<sa> -n <namespace>`
3. List bindings for SA: `kubectl get rolebindings,clusterrolebindings -A -o json | jq '... | select(.subjects[] | .name=="<sa>")'`
4. Check exact error in pod logs: `kubectl logs <pod>` — look for `403` or `Forbidden`
5. Review audit logs on the API server for denied operations

## Resolution steps

1. **Create a Role** with the required permissions:
   ```yaml
   apiVersion: rbac.authorization.k8s.io/v1
   kind: Role
   metadata:
     name: pod-reader
     namespace: production
   rules:
     - apiGroups: [""]
       resources: ["pods", "pods/log"]
       verbs: ["get", "list", "watch"]
   ```

2. **Bind the Role** to the ServiceAccount:
   ```yaml
   apiVersion: rbac.authorization.k8s.io/v1
   kind: RoleBinding
   metadata:
     name: pod-reader-binding
     namespace: production
   subjects:
     - kind: ServiceAccount
       name: my-app
       namespace: production
   roleRef:
     kind: Role
     name: pod-reader
     apiGroup: rbac.authorization.k8s.io
   ```

3. **For cluster-scoped resources** (Nodes, PVs, CRDs), use `ClusterRole` and `ClusterRoleBinding`

4. **Verify the fix**:
   ```bash
   kubectl auth can-i list pods --as=system:serviceaccount:production:my-app -n production
   ```

## Prevention

- Apply the principle of least privilege — grant only the verbs and resources each SA needs
- Use `kubectl auth can-i` in CI pipelines to validate RBAC before deploying
- Audit RBAC bindings regularly with tools like `rbac-lookup` or `kubectl-who-can`

## Example cluster state

```json
{
  "service_accounts": [{ "name": "app-worker", "namespace": "production" }],
  "role_bindings": [],
  "pods": [
    {
      "name": "app-worker-7d8c-qp2mn",
      "namespace": "production",
      "service_account": "app-worker",
      "status": "CrashLoopBackOff"
    }
  ]
}
```
