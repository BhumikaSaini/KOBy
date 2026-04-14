# etcd Disk Pressure

## Overview

etcd is the distributed key-value store that holds all Kubernetes cluster state. It is sensitive to both disk I/O performance and disk space. etcd writes to a Write-Ahead Log (WAL) and maintains a BoltDB database file. When disk space is exhausted or I/O latency is too high, etcd begins rejecting writes, which prevents the Kubernetes API server from persisting any changes.

## Symptoms

- `kubectl` commands hang or return timeout errors for write operations (apply, create, delete)
- etcd pod logs show: `mvcc: database space exceeded` — all writes are rejected
- etcd logs: `took too long to execute` — I/O latency is too high
- API server logs: `etcdserver: request timed out`
- `etcdctl endpoint status` shows `dbSize` near or at the quota limit (default 2GiB)
- Cluster read operations may still work while writes are completely blocked

## Common causes

- **Database size exceeds quota**: etcd default quota is 2GiB; accumulated key-value data and revisions fill it up
- **Accumulated revisions not compacted**: etcd keeps full revision history; without periodic compaction, the database grows unbounded
- **Large number of Kubernetes resources**: Thousands of Events, ConfigMaps, or Secrets fill the etcd database
- **Disk full on control plane node**: The filesystem hosting etcd data has no free space
- **Slow disk I/O**: HDD or heavily contended SSD causes WAL write timeouts; etcd requires fsync < 10ms

## Diagnostic steps

1. Check etcd database size: `ETCDCTL_API=3 etcdctl --endpoints=https://127.0.0.1:2379 endpoint status --write-out=table`
2. Check available disk space on control plane: `df -h /var/lib/etcd`
3. Read etcd logs: `kubectl logs -n kube-system etcd-<node>` or `journalctl -u etcd`
4. Count Kubernetes resources: `kubectl get events -A --no-headers | wc -l`
5. Measure disk I/O latency: `iostat -x 1 5`

## Resolution steps

1. **Compact old revisions** to free database space:
   ```bash
   # Get current revision
   ETCDCTL_API=3 etcdctl --endpoints=https://127.0.0.1:2379 endpoint status
   # Compact to current revision
   ETCDCTL_API=3 etcdctl --endpoints=https://127.0.0.1:2379 compact <revision>
   ```

2. **Defragment the database** to reclaim space on disk:
   ```bash
   ETCDCTL_API=3 etcdctl --endpoints=https://127.0.0.1:2379 defrag
   ```

3. **Increase the quota** if the database legitimately needs more space:
   ```bash
   # Add to etcd pod manifest: --quota-backend-bytes=4294967296  (4GiB)
   ```

4. **Enable auto-compaction** in etcd configuration:
   ```
   --auto-compaction-retention=1   # compact revisions older than 1 hour
   ```

5. **Delete excess Kubernetes Events** (they are the most common etcd space consumer):
   ```bash
   kubectl delete events -A --all
   ```

## Prevention

- Set `--auto-compaction-retention=1` on etcd to compact hourly
- Configure EventTTL on the API server: `--event-ttl=1h`
- Monitor etcd database size with alerts at 1.5GiB (75% of default 2GiB quota)
- Use SSD storage for the etcd data directory with dedicated IOPS

## Example cluster state

```json
{
  "etcd": {
    "db_size_bytes": 2100000000,
    "quota_bytes": 2147483648,
    "status": "alarm:NOSPACE"
  }
}
```
