# CronJob Failure

## Overview

A Kubernetes CronJob creates Job objects on a schedule (cron syntax). Failures can occur at three distinct levels: the CronJob failing to create Jobs at all, Jobs being created but failing to complete, or Jobs completing but with the wrong result. Diagnosing CronJob failures requires checking the CronJob spec, the most recent Job objects, and the pods those Jobs created.

## Symptoms

- `kubectl get cronjob <n>` shows `LAST SCHEDULE: <none>` or a very old timestamp
- `ACTIVE` column shows a non-zero count that never decreases — Jobs are stuck running
- No Job objects are created despite the schedule time passing
- Jobs are created but pods within them immediately enter `Error` or `OOMKilled`
- `kubectl describe cronjob <n>` → Events show `FailedNeedsStart: Cannot determine if job needs to be started`
- Missing schedule events if `startingDeadlineSeconds` is too short

## Common causes

- **Invalid cron expression**: A syntax error in the `schedule` field prevents the controller from parsing it; the CronJob silently never fires
- **concurrencyPolicy: Forbid with stuck active job**: A previous Job is still running; new Jobs are blocked until it finishes
- **suspended: true**: The CronJob has been explicitly suspended; no new Jobs are created
- **startingDeadlineSeconds too short**: If the CronJob controller restarts and misses the schedule by more than `startingDeadlineSeconds`, the job is skipped
- **Job pod failures exceeding backoffLimit**: The Job's pods fail repeatedly; the Job enters `Failed` state after `backoffLimit` attempts
- **ResourceQuota blocking Job pod creation**: The namespace doesn't have enough quota to create new pods for the Job

## Diagnostic steps

1. Inspect CronJob status: `kubectl describe cronjob <n> -n <namespace>`
2. Check recent Jobs: `kubectl get jobs -n <namespace> --sort-by=.metadata.creationTimestamp`
3. Inspect failing Job: `kubectl describe job <n> -n <namespace>` → Events
4. Read Job pod logs: `kubectl logs -l job-name=<job-name> -n <namespace> --previous`
5. Check if CronJob is suspended: `kubectl get cronjob <n> -o jsonpath='{.spec.suspend}'`

## Resolution steps

1. **Fix invalid cron expression** — validate syntax at [crontab.guru](https://crontab.guru):
   ```bash
   kubectl patch cronjob <n> -n <namespace> \
     -p '{"spec":{"schedule":"0 2 * * *"}}'
   ```

2. **Resume a suspended CronJob**:
   ```bash
   kubectl patch cronjob <n> -n <namespace> \
     -p '{"spec":{"suspend":false}}'
   ```

3. **Delete stuck active Jobs** to unblock `concurrencyPolicy: Forbid`:
   ```bash
   kubectl delete job <stuck-job-name> -n <namespace>
   ```

4. **Increase backoffLimit** if the Job occasionally fails transiently:
   ```yaml
   spec:
     template:
       spec: ...
     backoffLimit: 6   # retry up to 6 times
   ```

5. **Manually trigger a Job** to test without waiting for the schedule:
   ```bash
   kubectl create job --from=cronjob/<n> manual-test-job -n <namespace>
   ```

6. **Adjust startingDeadlineSeconds** to tolerate controller restarts:
   ```yaml
   spec:
     schedule: "0 2 * * *"
     startingDeadlineSeconds: 300   # allow up to 5 minutes late start
   ```

## Prevention

- Validate cron expressions before deployment using a cron linter
- Set `successfulJobsHistoryLimit: 3` and `failedJobsHistoryLimit: 3` to retain history for debugging
- Use `concurrencyPolicy: Replace` for idempotent jobs that should always run on schedule
- Monitor CronJob last-schedule age with alerts when it exceeds expected interval × 2

## Example cluster state

```json
{
  "cronjobs": [
    {
      "name": "nightly-report",
      "namespace": "analytics",
      "schedule": "0 2 * * *",
      "suspend": false,
      "last_schedule": null,
      "active_jobs": 1
    }
  ],
  "jobs": [
    {
      "name": "nightly-report-28512000",
      "namespace": "analytics",
      "status": "Running",
      "active": 1,
      "succeeded": 0,
      "failed": 0
    }
  ]
}
```
