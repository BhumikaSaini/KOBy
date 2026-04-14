# TLS Certificate Expiry

## Overview

TLS certificates have finite validity periods. In Kubernetes, TLS is used extensively: for the API server, etcd, kubelet, Ingress endpoints, and inter-service communication via service meshes. Expired certificates cause immediate, hard failures — TLS handshakes fail and connections are rejected. Cluster certificates on kubeadm clusters default to 1-year validity.

## Symptoms

- `kubectl` commands return: `Unable to connect to the server: x509: certificate has expired or is not yet valid`
- Pod logs show: `x509: certificate has expired` or `tls: failed to verify certificate`
- Ingress returns `502 Bad Gateway` or SSL handshake errors in browsers
- Control plane components (API server, etcd, controller-manager) log TLS errors and may fail to start
- cert-manager `Certificate` resources show `READY: False` with `CertificateExpired` reason

## Common causes

- **1-year cluster cert expiry**: kubeadm-managed clusters issue certificates valid for 1 year with no automatic renewal
- **cert-manager ACME failure**: Let's Encrypt certificate renewal fails due to DNS challenge errors, rate limits, or issuer misconfiguration
- **Manual certificate not rotated**: An operator-managed certificate was not renewed before its expiry date
- **Clock skew**: Node system clock is wrong, causing a valid certificate to appear expired or "not yet valid"
- **cert-manager controller down**: cert-manager pods are unhealthy, preventing automatic renewal

## Diagnostic steps

1. Check certificate expiry from client: `openssl s_client -connect <host>:<port> 2>/dev/null | openssl x509 -noout -dates`
2. For kubeadm clusters: `kubeadm certs check-expiration`
3. Check cert-manager Certificate objects: `kubectl get certificate -A`
4. Inspect cert-manager logs: `kubectl logs -n cert-manager -l app=cert-manager`
5. Check node time sync: `timedatectl` on each node; verify NTP is running

## Resolution steps

1. **For kubeadm cluster certificates**:
   ```bash
   sudo kubeadm certs renew all
   sudo systemctl restart kubelet
   ```
   Redistribute the updated kubeconfig if client certificates are also expired.

2. **For cert-manager managed Ingress TLS**:
   ```bash
   # Delete the Secret to force cert-manager to re-issue
   kubectl delete secret <tls-secret-name> -n <namespace>
   # Or annotate to trigger renewal:
   kubectl annotate certificate <n> -n <namespace> cert-manager.io/issue-temporary-certificate="true"
   ```

3. **For manually managed certificates** — replace Secret data with new certificate:
   ```bash
   kubectl create secret tls <n> --cert=new.crt --key=new.key -n <namespace> --dry-run=client -o yaml | kubectl apply -f -
   ```

4. **Fix clock skew**:
   ```bash
   sudo timedatectl set-ntp true
   sudo chronyc makestep
   ```

5. Restart affected workloads (Ingress controller, pods using the TLS Secret) after renewal.

## Prevention

- Enable kubeadm certificate auto-renewal by renewing annually or via cron before expiry
- Use cert-manager with automatic renewal (renewBefore field) for all Ingress TLS
- Monitor certificate expiry with Prometheus `certmanager_certificate_expiration_timestamp_seconds` metric
- Alert when any certificate is within 30 days of expiry

## Example cluster state

```json
{
  "certificates": [
    {
      "name": "api-tls",
      "namespace": "production",
      "status": "False",
      "reason": "CertificateExpired",
      "expiry": "2024-01-15T00:00:00Z"
    }
  ]
}
```
