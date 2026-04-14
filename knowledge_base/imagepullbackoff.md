# ImagePullBackOff

## Overview

ImagePullBackOff (and the initial transient state ErrImagePull) occurs when Kubernetes cannot pull the container image specified in a pod spec. Like CrashLoopBackOff, Kubernetes applies exponential back-off between retry attempts. The pod never progresses to Running state.

## Symptoms

- `kubectl get pods` shows STATUS: `ImagePullBackOff` or `ErrImagePull`
- The `READY` column shows `0/N`
- `kubectl describe pod <n>` events show:
  - `Failed to pull image "<image>": rpc error: ... not found`
  - `Back-off pulling image "<image>"`
- No containers are running; the pod is stuck before container creation
- `kubectl describe pod` → `Containers` section shows `Image: <image>` but no `Container ID`

## Common causes

- **Image tag does not exist**: The tag was mis-typed or was never pushed to the registry
- **Wrong registry URL**: Image path points to a private registry but the full registry hostname is omitted
- **Missing imagePullSecret**: The registry requires authentication but no pull secret is configured on the pod or service account
- **Expired or invalid credentials**: The imagePullSecret exists but the token has expired or was rotated
- **Network/firewall blocking registry access**: Node cannot reach the registry endpoint
- **Rate limiting**: Docker Hub free tier limits anonymous pulls; nodes hit the limit
- **Registry is down**: Transient registry unavailability

## Diagnostic steps

1. Get the full error: `kubectl describe pod <n> -n <namespace>` → `Events`
2. Confirm the image exists: `docker pull <image>` or check registry UI
3. Inspect secrets: `kubectl get secrets -n <namespace>` — look for docker-registry type
4. Check ServiceAccount: `kubectl get serviceaccount <sa> -n <namespace> -o yaml` → `imagePullSecrets`
5. Test node network access to registry: `kubectl run test --image=busybox:1.35 --restart=Never -it -- wget https://<registry>`

## Resolution steps

1. **Verify the image tag**: Check the registry for the exact tag; update the pod spec if wrong
2. **Add a pull secret**:
   ```bash
   kubectl create secret docker-registry regcred \
     --docker-server=<registry> \
     --docker-username=<user> \
     --docker-password=<password> \
     -n <namespace>
   ```
3. **Reference the secret** in the pod spec:
   ```yaml
   imagePullSecrets:
     - name: regcred
   ```
4. **Or patch the ServiceAccount** so all pods in the namespace inherit the secret:
   ```bash
   kubectl patch serviceaccount default -n <namespace> \
     -p '{"imagePullSecrets": [{"name": "regcred"}]}'
   ```
5. **For rate limiting**: Configure an authenticated Docker Hub pull secret or use a mirror

## Prevention

- Use SHA digest pinning (`image: myrepo/api@sha256:...`) for production workloads
- Pre-populate imagePullSecrets on the default ServiceAccount in each namespace at namespace creation time
- Run a private registry mirror or proxy cache to avoid external rate limits
- Validate image tags exist in CI before pushing manifests to the cluster

## Example cluster state

```json
{
  "pods": [
    {
      "name": "frontend-84cbf-q7kn2",
      "namespace": "staging",
      "status": "ImagePullBackOff",
      "containers": [
        {
          "name": "frontend",
          "image": "myrepo/frontend:feature-login-v2",
          "ready": false
        }
      ]
    }
  ]
}
```
