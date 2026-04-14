# API Server Unreachable

## Overview

The Kubernetes API server is the single entry point for all cluster management operations. When it is unreachable, no `kubectl` commands work, controllers cannot reconcile state, and kubelet cannot report node status. The cluster continues to run existing workloads using cached state but cannot be changed. Recovering the API server is always a control-plane-level operation requiring SSH access.

## Symptoms

- `kubectl` commands return: `Unable to connect to the server: dial tcp <ip>:6443: connect: connection refused`
- All kubectl operations time out or immediately fail
- Nodes eventually show `NotReady` as kubelet heartbeats fail
- Controllers (scheduler, controller-manager) log `connection refused` or `transport: Error while dialing`
- New pods cannot be scheduled; existing pods continue running from kubelet cached state
- Cloud provider load balancers show the API server health check as unhealthy

## Common causes

- **kube-apiserver static pod crashed**: The kube-apiserver static pod on the control plane node crashed or was OOMKilled
- **Control plane node down**: The underlying VM or bare-metal node hosting the API server is offline
- **etcd unavailable**: The API server cannot reach etcd and refuses to serve requests to avoid serving stale data
- **Certificate expiry**: The API server's TLS certificate expired; it cannot serve HTTPS connections
- **Disk full on control plane**: The API server or etcd data directory ran out of disk space
- **Misconfigured kube-apiserver flags**: A recent change to `/etc/kubernetes/manifests/kube-apiserver.yaml` caused startup failure
- **Firewall change**: A network security group or firewall rule now blocks port 6443

## Diagnostic steps

All steps below require direct access to the control plane node (SSH).

1. Check kube-apiserver static pod: `crictl ps | grep kube-apiserver`
2. Read API server logs: `crictl logs <container-id>` or `journalctl -u kubelet | grep apiserver`
3. Check the static pod manifest: `cat /etc/kubernetes/manifests/kube-apiserver.yaml`
4. Check disk space: `df -h /` and `df -h /var/lib/etcd`
5. Verify etcd health: `ETCDCTL_API=3 etcdctl --endpoints=https://127.0.0.1:2379 endpoint health --cacert=/etc/kubernetes/pki/etcd/ca.crt --cert=/etc/kubernetes/pki/etcd/server.crt --key=/etc/kubernetes/pki/etcd/server.key`
6. Check certificate dates: `openssl x509 -noout -dates -in /etc/kubernetes/pki/apiserver.crt`

## Resolution steps

1. **Restart kubelet** to re-create the kube-apiserver static pod:
   ```bash
   sudo systemctl restart kubelet
   sleep 30
   crictl ps | grep kube-apiserver
   ```

2. **Check and fix the static pod manifest** if kubelet fails to create the pod:
   ```bash
   sudo vi /etc/kubernetes/manifests/kube-apiserver.yaml
   # Fix any syntax errors or invalid flags; kubelet auto-reloads static pod manifests
   ```

3. **Renew expired certificates** on a kubeadm cluster:
   ```bash
   sudo kubeadm certs renew apiserver
   sudo systemctl restart kubelet
   ```

4. **Free disk space** if the node is full:
   ```bash
   sudo crictl rmi --prune
   sudo journalctl --vacuum-size=200M
   ```

5. **Recover etcd** if it is the underlying cause (see etcd Disk Pressure KB article)

6. **Check firewall rules** if the node itself is running but port 6443 is blocked:
   ```bash
   sudo ss -tlnp | grep 6443   # confirm kube-apiserver is actually listening
   ```

## Prevention

- Set up multi-master (HA) control plane with a load balancer in front of API servers
- Monitor the API server endpoint externally from outside the cluster
- Set disk usage alerts for the control plane node at 70%
- Automate certificate renewal with kubeadm pre-expiry checks via cron

## Example cluster state

```json
{
  "nodes": [],
  "control_plane": {
    "node": "master-1",
    "api_server_status": "Unreachable",
    "last_heartbeat": "2024-03-15T14:30:00Z"
  }
}
```
