# DNS/CoreDNS Failure

## Overview

CoreDNS is the default DNS server in Kubernetes clusters. It resolves cluster-internal service names (e.g. `my-service.namespace.svc.cluster.local`) and forwards external DNS lookups to upstream resolvers. When CoreDNS is unavailable or misconfigured, pods cannot resolve service names, causing application-level connectivity failures even when pod-to-pod IP routing is healthy.

## Symptoms

- `nslookup kubernetes.default` or `dig` inside pods returns `SERVFAIL` or times out
- Pods fail to connect to services by DNS name; direct ClusterIP connections succeed
- `kubectl exec <pod> -- nslookup my-service` returns `server can't find my-service: NXDOMAIN`
- CoreDNS pods in `kube-system` are `CrashLoopBackOff`, `Pending`, or show high error rates
- Applications log connection errors with "could not resolve host" messages

## Common causes

- **CoreDNS pod down**: CoreDNS pods are crashing, pending, or evicted
- **kube-dns Service misconfigured**: The `kube-dns` Service in `kube-system` doesn't select healthy CoreDNS pods
- **CoreDNS ConfigMap error**: Syntax error in the `coredns` ConfigMap `Corefile` causes CoreDNS startup failure
- **NetworkPolicy blocking DNS**: A NetworkPolicy prevents pods from reaching CoreDNS on UDP/TCP port 53
- **Resource exhaustion**: CoreDNS is OOMKilled due to DNS query floods or insufficient memory limits
- **Node-level DNS misconfiguration**: `/etc/resolv.conf` on the node points to a broken upstream resolver

## Diagnostic steps

1. Check CoreDNS pod health: `kubectl get pods -n kube-system -l k8s-app=kube-dns`
2. Read CoreDNS logs: `kubectl logs -n kube-system -l k8s-app=kube-dns`
3. Check kube-dns service endpoints: `kubectl get endpoints kube-dns -n kube-system`
4. Inspect Corefile config: `kubectl get configmap coredns -n kube-system -o yaml`
5. Test DNS from a debug pod: `kubectl run dns-test --image=busybox:1.35 --restart=Never -it -- nslookup kubernetes.default`

## Resolution steps

1. **Restart CoreDNS pods** if they are stuck:
   ```bash
   kubectl rollout restart deployment/coredns -n kube-system
   ```

2. **Fix ConfigMap syntax error** if CoreDNS won't start:
   ```bash
   kubectl edit configmap coredns -n kube-system
   # Validate Corefile syntax; check for malformed blocks
   ```

3. **Allow DNS traffic** if NetworkPolicy blocks it — add an egress rule to affected pods:
   ```yaml
   egress:
     - ports:
         - port: 53
           protocol: UDP
         - port: 53
           protocol: TCP
   ```

4. **Increase CoreDNS resources** if OOMKilled:
   ```bash
   kubectl edit deployment coredns -n kube-system
   # Increase memory limit to e.g. 256Mi
   ```

5. **Scale CoreDNS replicas** for query load:
   ```bash
   kubectl scale deployment coredns --replicas=3 -n kube-system
   ```

## Prevention

- Monitor CoreDNS with alerts on pod restarts and DNS error rate metrics
- Add CoreDNS autoscaling using the `cluster-proportional-autoscaler`
- Use NodeLocal DNSCache to reduce load on CoreDNS and improve per-node DNS latency
- Validate the Corefile before applying with `coredns -conf Corefile -validate`

## Example cluster state

```json
{
  "pods": [
    {
      "name": "coredns-6d8c4cb4d-xp2qm",
      "namespace": "kube-system",
      "status": "CrashLoopBackOff",
      "restarts": 6,
      "labels": { "k8s-app": "kube-dns" }
    }
  ]
}
```
