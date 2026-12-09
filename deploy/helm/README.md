# Cognition Fabric Helm charts

Kubernetes packaging for the Cognition Fabric application components. Charts
live here with the Compose stack ([ADR 0004](../../docs/decisions/0004-include-deployment-in-monorepo.md)).

This is not a replacement for `task deploy:up`. Helm covers `ioc-scale-db`,
Management, CFN, and the UI. The Python Template CE has a **standalone**
chart at `deploy/helm/template-ce/` (`task helm:template-ce:up`); it is not
an umbrella subchart and is not part of `task helm:up`. SCOPE is a separate
Helm chart in the SCOPE repository (not this umbrella). Compose remains the
path for the Go Demo CE and the Enforcement Proxy.

## Layout

```
deploy/helm/
  README.md                  # operator guide (this file)
  cognition-fabric/          # umbrella (lint / template only for local tasks)
    README.md
    charts/ioc-scale-db/
    charts/cf-mgmt/
    charts/cfn/
    charts/cf-ui/
  template-ce/               # sample CE; not an umbrella subchart
    README.md
  ci/                        # lint/template fixtures (not packaged)
```

`task helm:*:up` installs each unpacked subchart as its **own Helm release**.
Do not also `helm upgrade` the umbrella in the same namespace;
`fullnameOverride` would collide. SCOPE, the Demo CE, and the Enforcement
Proxy stay outside this umbrella. Prefer in-cluster Template CE over
Compose Template CE so CFN can dial ClusterIP `template-ce`.

## Prerequisites

- Helm 3.18.4 (the version CI installs)
- kubectl
- A kube-context (Docker Desktop Kubernetes, kind, or k3d). For kind, install
  the `kind` CLI and run `task cluster:up`.
- Published image access (`ghcr.io/ioc-project/ioc-scale-db`,
  `ioc-scale-cf-mgmt-svc`, `ioc-scale-cfn-svc`, `ioc-scale-cf-ui`, and
  `ioc-scale-cf-demo-ce/template-ce` for the optional Template CE chart),
  same as Compose

Install Helm and kubectl in addition to the Compose toolchain in
[`deploy/README.md`](../README.md).

## Local install (db + Management + CFN + UI)

1. Copy root `.env.example` to `.env` and set `NEXTAUTH_SECRET`,
   `IOC_SCALE_DB_USER`, `IOC_SCALE_DB_PASSWORD`, `ADMIN_USER_PASSWORD`, and
   `JWT_SECRET_KEY`.
2. If you do not already have a kube-context, create a kind cluster:

   ```bash
   task cluster:up
   ```

   Override the cluster name with `KIND_CLUSTER_NAME` (default `cognition-fabric`)
   and the node image with `KIND_NODE_IMAGE` (default `kindest/node:v1.37.0`).
   `cluster:up` ignores root `.env` `DOCKER_DEFAULT_PLATFORM` and pulls the
   host-native node image (`linux/arm64` on Apple Silicon). Leave
   `DOCKER_DEFAULT_PLATFORM=linux/amd64` in `.env` for Compose; do not use it
   for kind. Skip this step for Docker Desktop Kubernetes or an existing
   cluster. Delete the cluster with `task cluster:down`.
3. Do not run `task deploy:up` for this path (it starts Compose Management,
   UI, and CFN). Compose Demo CE is not a verify gate: an in-cluster CFN
   pod cannot resolve Docker DNS (`ioc-scale-cf-demo-ce`) without a
   host-gateway rewrite (`getent ahostsv4` on kind).
4. Install db, then Management, then CFN, then UI:

   ```bash
   task helm:up
   ```

   That only calls `task helm:db:up`, `task helm:mgmt:up`, `task helm:cfn:up`,
   and `task helm:ui:up` in that order. CFN registers with Management at
   startup and exits if Management is down, so do not run `helm:cfn:up`
   first. Each uses `--wait`.
5. Stop Compose Management, UI, and CFN if they hold host ports 9000, 9001,
   and 9002:

   ```bash
   docker stop ioc-scale-cf-mgmt-svc ioc-scale-cf-mgmt-plane-ui ioc-scale-cfn-svc
   ```

6. Port-forward ClusterIP Services (blocking; Ctrl-C stops all):

   ```bash
   task helm:pf
   ```

   Or `task helm:mgmt:pf` / `task helm:ui:pf` / `task helm:cfn:pf`. gRPC
   `:9003` needs a separate `kubectl port-forward svc/cfn 9003:9003`.
7. Open http://localhost:9001 and sign in (`admin` / `ADMIN_USER_PASSWORD`).
   The UI pod talks to Management at `http://cf-mgmt:9000`. Management talks
   to CFN at `http://cfn:9002`. CFN talks to Management at
   `http://cf-mgmt:9000` and Postgres at `ioc-scale-db:5432` (`cfn_audit`).
8. Optional: install SCOPE from the SCOPE repository into namespace
   `scope` after `task helm:db:up` (`helm:db:up` creates `cognition_store`).
   Point the SCOPE API at `ioc-scale-db.default.svc.cluster.local` /
   `cognition_store` and use the CF-flavored API image
   (`scope-cognition-fabric-ioc-analytics-api` plus
   `SCOPE_ENABLE_COGNITION_FABRIC_ENDPOINTS=true`). The gateway Service is
   `svc/scope` (not `scope-gateway`):
   `kubectl -n scope port-forward svc/scope 8080:8080`.
   Compose SCOPE is still valid; it is a **second** Postgres if you also
   keep Compose `ioc-scale-db`.
9. Optional: install the sample Template CE (after CFN is Ready):

   ```bash
   HELM_COGNITION_STORE_URL=http://scope-api.scope.svc.cluster.local:8000 \
     task helm:template-ce:up
   ```

   Omit `HELM_COGNITION_STORE_URL` if SCOPE is not installed. That is a
   separate release and is not part of `task helm:up`. The CE registers at
   `http://cfn:9002` and advertises ClusterIP `template-ce` (`50051` gRPC,
   `8081` health). `CE_NAME` defaults to `template-ce`. Stop with
   `task helm:template-ce:down`.
10. Optional: run host NOA (`task run:full-mas`). It is not a Helm
    release. Forward CFN gRPC and, if SCOPE is in-cluster, the SCOPE OTel
    collector, in addition to `task helm:pf`:

   ```bash
   kubectl -n default port-forward svc/cfn 9003:9003
   kubectl -n scope port-forward svc/scope-otel-collector 4318:4318
   ```

`task helm:up` uses published images. It does not build from this checkout.
Override `CF_REGISTRY`, `IOC_SCALE_DB_TAG` (default `0.2.0`),
`CF_MGMT_SVC_TAG`, `CFN_SVC_TAG`, `CF_UI_TAG`, and `CF_TEMPLATE_CE_TAG` in
`.env` the same way as Compose. `CFN_NAME` defaults to `My Cognition Fabric Node` so Management
can attach Default Workspace.

Stop the Helm releases with `task helm:down` (Template CE if present, then
UI, then CFN, then Management, then db). That also `helm uninstall`s a
leftover umbrella release named `${HELM_RELEASE:-cognition-fabric}`
(`--ignore-not-found`). Compose is left running.

### UI only (Compose Management)

```bash
HELM_MGMT_INTERNAL_URL=http://host.docker.internal:9000 task helm:ui:up
```

On kind, `host.docker.internal` is not in pod DNS. Resolve an IPv4 host IP
with `getent ahostsv4` (not `getent hosts`; IPv6 broke login):

```bash
gw=$(docker run --rm --add-host=host.docker.internal:host-gateway alpine:3 \
  getent ahostsv4 host.docker.internal | awk '{print $1; exit}')
HELM_MGMT_INTERNAL_URL="http://${gw}:9000" task helm:ui:up
```

`HELM_MGMT_INTERNAL_URL` is applied only when set. The default for
`helm:ui:up` is in-cluster `http://cf-mgmt:9000`.

### leftover Compose CFN

`helm:mgmt:up` defaults `cfn.url` to in-cluster `http://cfn:9002`. Set
`HELM_CFN_URL` only when Management should still call Compose CFN. On kind
that must be an IPv4 host IP (`getent ahostsv4`).

To point Compose CFN at the in-cluster Helm database instead of charting CFN
(`cfn_audit` is created on first `helm:db:up`):

```bash
docker stop ioc-scale-db
task helm:db:pf
```

In root `.env`:

```bash
CFN_POSTGRES_HOST=host.docker.internal
CFN_POSTGRES_PORT=5456
```

Recreate CFN without starting Compose Postgres (`depends_on` would bring it back):

```bash
docker compose --env-file .env -f deploy/docker-compose.yml up -d --no-deps --force-recreate ioc-scale-cfn-svc
```

Skip `task cluster:up` if you already use Docker Desktop Kubernetes or another
cluster you intend to keep as the current kube-context.
`task cluster:down` deletes that cluster.

## Values

### cf-ui

| Key | Maps to | Notes |
|---|---|---|
| `mgmt.internalUrl` | `CFN_UI_API_BASE_URL` | Required. Next.js server and NextAuth → Management. |
| `mgmt.publicUrl` | `NEXT_PUBLIC_CFN_UI_API_BASE_URL` | Required. Browser → Management. Never in-cluster DNS. |
| `auth.url` | `NEXTAUTH_URL` | Public UI origin. |
| `auth.secret` | `NEXTAUTH_SECRET` | Required unless `auth.existingSecret` is set. Do not commit it. |
| `service.type` | | `ClusterIP` (default). Use port-forward or Ingress, not NodePort. |

### cf-mgmt

| Key | Maps to | Notes |
|---|---|---|
| `postgres.host` | `POSTGRES_HOST` | Required. Default `ioc-scale-db` from `helm:mgmt:up`. |
| `cfn.url` | `CFN_SVC_URL` | Required. Default `http://cfn:9002` from `helm:mgmt:up`. |
| `auth.adminPassword` | `ADMIN_USER_PASSWORD` | Required unless `auth.existingSecret`. Hashed only when admin is first created. |
| `auth.jwtSecret` | `JWT_SECRET_KEY` | Required unless `auth.existingSecret`. |
| `auth.existingSecret` | | Optional. Must contain keys `POSTGRES_USER`, `POSTGRES_PASSWORD`, `ADMIN_USER_PASSWORD`, `JWT_SECRET_KEY`. |
| `replicaCount` | | Keep `1`. Alembic runs in the entrypoint. Deployment strategy is `Recreate`. |

No initContainer. `task helm:db:up --wait` (StatefulSet Ready plus the
ensure-databases hook Job) must succeed before `helm:mgmt:up`. A long
startupProbe covers Alembic before uvicorn listens.

### cfn

| Key | Maps to | Notes |
|---|---|---|
| `mgmt.url` | `MGMT_URL` | Required. Default `http://cf-mgmt:9000`. Override with `HELM_MGMT_INTERNAL_URL` (same name as UI). |
| `postgres.host` | `POSTGRES_HOST` | Required. Default `ioc-scale-db`. |
| `postgres.database` | `POSTGRES_AUDIT_DB` | `cfn_audit` (not `POSTGRES_DB`). |
| `cfn.name` | `CFN_NAME` | Default `My Cognition Fabric Node`. Must match Management `CFN_NAME` for Default Workspace. |
| `cfn.ip` | `CFN_IP` | Omit so the pod IPv4 is auto-detected. Do not set Compose’s `Not Set`. |
| `auth.existingSecret` | | Optional. Keys `POSTGRES_USER`, `POSTGRES_PASSWORD`. |
| `replicaCount` | | Keep `1`. Strategy is `Recreate`. |

No initContainer. Run `helm:mgmt:up --wait` first: registration fatals if
Management is down. A long startupProbe covers migrate + register + HTTP bind.
Do not copy uid 1001 from cf-mgmt; CFN image `appuser` is uid 1000.

### template-ce

Standalone chart at `deploy/helm/template-ce/`. Not an umbrella subchart.

| Key | Maps to | Notes |
|---|---|---|
| `cfn.url` | `CFN_URL` | Required. Default `http://cfn:9002` from `helm:template-ce:up`. Override with `HELM_TEMPLATE_CE_CFN_URL` only (do not reuse `HELM_CFN_URL`). |
| `ce.advertisedHost` | `COGNITION_ENGINE_HOST` | Empty uses the Service name (chart fullname). CFN must resolve it. |
| `ce.name` | `CE_NAME` | Default `template-ce`. |
| `ce.decision` | `TEMPLATE_CE_DECISION` | Default `allow`. |
| `cognitionStore.url` | `COGNITION_STORE_URL` | Optional. In-cluster SCOPE: `http://scope-api.scope.svc.cluster.local:8000`. |
| `replicaCount` | | Keep `1`. Strategy is `Recreate`. |
| `service.healthPort` | `HEALTH_PORT` | `8081` (image default). `task helm:template-ce:pf` is `8082:8081` so it does not collide with Compose SCOPE on host `8081`. |

Image uid is `1001`. Do not pin a container `platform`. Apply
`HELM_COGNITION_STORE_URL` only when set. Run after `helm:cfn:up --wait`.

### ioc-scale-db

| Key | Maps to | Notes |
|---|---|---|
| `auth.username` / `auth.password` | `POSTGRES_USER` / `POSTGRES_PASSWORD` | Required unless `auth.existingSecret` (those two keys). |
| `auth.database` | `POSTGRES_DB` | Maintenance DB (`ioc-scale-db`), not `cfn_mgmt`. |
| `persistence.storageClassName` | | Omit for the cluster default. Do not set `""`. |
| `image.tag` | | Compose pin `0.2.0`. Do not set a container `platform`. |

The official Postgres entrypoint starts as root and `gosu`s to uid 999.
The chart sets `fsGroup: 999` and does not set `runAsNonRoot`. Restricted
PodSecurity admission may need a later follow-up.

## Objects

- **ioc-scale-db:** Secret, ConfigMap (init scripts), StatefulSet + PVC,
  ClusterIP `:5432`, post-install/post-upgrade Job (`ensure-databases.sh`)
- **cf-mgmt:** ConfigMap, Secret, Deployment, ClusterIP `:9000`
- **cfn:** ConfigMap, Secret, Deployment, ClusterIP `:9002` / `:9003`
- **cf-ui:** ConfigMap, Secret (`NEXTAUTH_SECRET`), Deployment, ClusterIP
  `:9001`, optional Ingress (off)
- **template-ce (standalone):** ConfigMap, Deployment, ClusterIP `:50051` /
  `:8080` / `:8081`. No Secret.

## Checks

```bash
task helm:lint
```

That runs `helm lint` on each subchart, the umbrella, and standalone
`template-ce`, using fixture values in `deploy/helm/ci/` (outside the
charts so they are not packaged). CI job `helm` in
`.github/workflows/ci.yaml` runs the same lints plus `helm template` and
fail-closed checks (Helm 3.18.4). It does not stand up a cluster or pull
images.
