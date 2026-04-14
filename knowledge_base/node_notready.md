# Node NotReady

## Overview

A Kubernetes node enters `NotReady` state when the control plane loses contact with the node's kubelet or when the kubelet reports that one or more node conditions (DiskPressure, MemoryPressure, PIDPressure, NetworkUnavailable) are in a bad state. After a configurable `node-failure-timeout` (default 5 minutes), pods on the node are evicted and rescheduled elsewhere.

## Symptoms

- `kubectl get nodes` shows STATUS: `NotReady` for one or more nodes
- Pods on the node show `Unknown` or `Terminating` state
- New pods are not scheduled to the NotReady node
- `kubectl describe node <n>` shows conditions with `False` or `Unknown` for `Ready`
- Events show `NodeNotReady` and potentially `DiskPressure`, `MemoryPressure`, or `NetworkUnavailable`
- Workloads on the affected node become unavailable until evicted and rescheduled

## Common causes

- **kubelet stopped or crashed**: The kubelet process on the node has stopped; most common cause
- **DiskPressure**: Node disk usage exceeds the configured eviction threshold
- **MemoryPressure**: Node available memory drops below the eviction threshold
- **Network partition**: The node cannot communicate with the API server (network split-brain)
- **Container runtime failure**: containerd or CRI-O has crashed or become unresponsive
- **Hardware failure**: Kernel panic, hardware fault, or cloud provider instance failure
- **Certificate expiry**: kubelet's serving certificate has expired, preventing API server communication

## Diagnostic steps

1. Check node conditions: `kubectl describe node <n>` → `Conditions` section
2. SSH to the node and check kubelet: `systemctl status kubelet`
3. Read kubelet journal: `journalctl -u kubelet -n 100 --no-pager`
4. Check disk space: `df -h`
5. Check container runtime: `systemctl status containerd` or `systemctl status docker`
6. Check node resource usage: `free -h` (memory), `df -h` (disk)

## Resolution steps

1. **Restart kubelet** if it has stopped:
   ```bash
   sudo systemctl restart kubelet
   systemctl status kubelet   # verify it is Active
   ```

2. **Free disk space** for DiskPressure:
   ```bash
   docker system prune -af   # remove unused images
   crictl rmi --prune          # for containerd
   journalctl --vacuum-size=100M  # trim journal
   ```

3. **Restart container runtime** if it is unresponsive:
   ```bash
   sudo systemctl restart containerd
   sudo systemctl restart kubelet
   ```

4. **Cordon and drain** the node if it cannot be recovered:
   ```bash
   kubectl cordon <node-name>
   kubectl drain <node-name> --ignore-daemonsets --delete-emptydir-data
   ```

5. **Replace the node** in cloud environments by terminating and letting the autoscaling group provision a new one

## Prevention

- Set up disk usage monitoring and alerts at 70% usage threshold
- Configure kubelet eviction thresholds: `--eviction-hard=memory.available<100Mi,nodefs.available<10%`
- Use Cluster Autoscaler to automatically replace unhealthy nodes
- Regularly rotate and renew kubelet serving certificates

## Example cluster state

```json
{
  "nodes": [
    {
      "name": "worker-node-3",
      "status": "NotReady",
      "conditions": [
        { "type": "DiskPressure", "status": "True" },
        { "type": "Ready", "status": "False", "reason": "KubeletHasInsufficientDisk" }
      ]
    }
  ]
}
```
