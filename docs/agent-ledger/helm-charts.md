# Helm chart packaging

**Scope:** Cognition Fabric Helm charts under `deploy/helm/`.
**Guidance:** Keep one umbrella chart at `deploy/helm/cognition-fabric/` with
application charts as unpacked subcharts in `charts/` (`ioc-scale-db`,
`cf-mgmt`, `cfn`, `cf-ui`). Do not gitignore `charts/`. Do not add helper
shell scripts for lint/install; `task helm:lint` and `task helm:*:up` invoke
Helm directly. Local install is four releases (`task helm:db:up`,
`helm:mgmt:up`, `helm:cfn:up`, `helm:ui:up`); `task helm:up` only calls
those sequentially (db, then mgmt, then cfn, then ui). The sample Template
CE is a standalone chart at `deploy/helm/template-ce/` (`task
helm:template-ce:up` / `down`); do not add it to the umbrella or to
`helm:up`. CFN fatals if
Management registration fails, so cfn must follow mgmt `--wait`. Do not
`helm upgrade` the umbrella in the same namespace as those releases.
`task cluster:up` unsets `DOCKER_DEFAULT_PLATFORM` (Compose often sets
`linux/amd64`), pulls host-arch `kindest/node:v1.37.0` (`linux/arm64` on
Apple Silicon), and runs `kind create cluster --image` with no config
file. It does not patch CoreDNS. `task cluster:down` deletes that
cluster. Override with `KIND_CLUSTER_NAME` / `KIND_NODE_IMAGE`. Secrets
(`NEXTAUTH_SECRET`, `JWT_SECRET_KEY`, DB and admin passwords) belong in a
Secret, not a ConfigMap. Call Helm `required` in templates, not in
`values.yaml`. Do not pin a container `platform` on the DB chart. Omit empty
`storageClassName`. DB `podSecurityContext.fsGroup` is 999; leave the image
entrypoint as root. Mount `02-init-multi-db.sh` with `subPath`. cf-mgmt and
cfn have no initContainer; `helm:db:up --wait` (STS Ready on `cfn_mgmt` /
`cfn_audit` plus the ensure-databases hook Job) is the DB gate. Long
startupProbes cover Alembic (mgmt) and migrate+register (cfn). Both use
`Recreate`. First-boot `CREATE DATABASE` is idempotent so it can race the
Job. Timeouts for db/mgmt/cfn are 10m. Default in-cluster URLs:
`http://cf-mgmt:9000`, `http://cfn:9002`. Apply `HELM_MGMT_INTERNAL_URL` /
`HELM_CFN_URL` only when set. Template CE uses
`HELM_TEMPLATE_CE_CFN_URL` (default `http://cfn:9002`), not `HELM_CFN_URL`.
Always pass `cognitionStore.url` on `helm:template-ce:up` (empty omits the
env). `task helm:template-ce:pf` is `8082:8081` so it does not collide with
Compose SCOPE on 8081. CFN `CFN_NAME` must be `My Cognition Fabric
Node` (root `.env`) for Default Workspace association; omit `CFN_IP` so the
pod IP is auto-detected. CFN image uid is 1000, not 1001. On kind, any
remaining host-gateway URL must use `getent ahostsv4`, not `getent hosts`.
Compose CFN can still use the Helm DB via `CFN_POSTGRES_HOST` /
`task helm:db:pf` / `docker compose ... --no-deps`. Prefer in-cluster
Template CE so CFN dials Service DNS `template-ce` (health `8081`, image
uid 1001). Omit `COGNITION_STORE_URL` unless `HELM_COGNITION_STORE_URL` is
set. Empty `ce.advertisedHost` uses the chart fullname. In-cluster SCOPE
(separate repo, namespace `scope`) talks to
`ioc-scale-db.default.svc.cluster.local` / `cognition_store`; Template CE
uses `HELM_COGNITION_STORE_URL=http://scope-api.scope.svc.cluster.local:8000`.
SCOPE gateway Service is `svc/scope`. Compose Demo CE still needs a
host-gateway `health_url` from an in-cluster CFN pod (kind:
`getent ahostsv4`); that hybrid is not a verify gate.
**Why:** Compose already lives in `deploy/` ([ADR 0004](../decisions/0004-include-deployment-in-monorepo.md)).
Unpacked subcharts avoid `helm dependency build` and packed `.tgz` files.
Empty default URLs must fail closed so the browser never receives in-cluster DNS.
`GET /api/config` `apiBaseUrl` is sourced only from
`NEXT_PUBLIC_CFN_UI_API_BASE_URL`; do not fall back to `CFN_UI_API_BASE_URL`.
Read it with `process.env['NEXT_PUBLIC_CFN_UI_API_BASE_URL']` in
`cf-ui/app/api/config/route.ts` (dot notation inlines at image build).
That split is documented in `cf-ui/README.md`.
Separate releases keep `--set-string` from one task from wiping another.
**Evidence:** Issues #175–#178, `deploy/helm/README.md`, `cf-ui/README.md`, `cf-ui/app/api/config/route.ts`, `task helm:up`, and
`task cluster:up`.
**Revisit when:** charts are published to OCI, restricted PodSecurity blocks
the DB root entrypoint, or Demo CE / Enforcement join the cluster.
