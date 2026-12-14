# Helm chart packaging

**Scope:** Cognition Fabric Helm charts under `deploy/helm/`.

**Guidance:** Keep one parent chart at `deploy/helm/cognition-fabric/` with
application charts as unpacked subcharts in `charts/` (`cf-mgmt`, `cfn`,
`cf-ui`; empty `repository:` in `Chart.yaml`). `ioc-scale-db` is published on
its own and lives at `deploy/helm/ioc-scale-db/`; the parent depends on the
published chart (`oci://ghcr.io/ioc-project/charts`), which `helm dependency
update` downloads (`task helm:deps`, run by `helm:lint` and `helm:up`).
Do not gitignore `charts/` (the unpacked subcharts live there), but `charts/*.tgz`
and `Chart.lock` are ignored. Do not add helper
shell scripts for lint/install; `task helm:lint` and `task helm:*:up` invoke
Helm directly. Local install is one release (`task helm:up` of
`cognition-fabric/`). Enable `cfn.mgmt.waitForReady` on that chart so an
initContainer waits for Management `/health` before CFN registerOnStartup
(otherwise CFN exits and restarts). Per-chart tasks (`helm:db:up`,
`helm:mgmt:up`, `helm:cfn:up`, `helm:ui:up`) are hybrid or partial
installs; do not mix them with `helm:up` in the same namespace
(`fullnameOverride` would collide). The sample Template CE is a standalone
chart at `deploy/helm/template-ce/` (`task helm:template-ce:up` / `down`);
do not add it to `cognition-fabric/` or to `helm:up`. `task helm:*:up`
always sets a fixed `fullnameOverride` (`ioc-scale-db`, `cf-mgmt`, `cfn`,
`cf-ui`, `template-ce`) so Service DNS and `helm:*:pf` stay stable if
`HELM_*_RELEASE` changes. Sequential `helm:cfn:up` follows mgmt `--wait`
and leaves `mgmt.waitForReady` false.
`task cluster:up` unsets `DOCKER_DEFAULT_PLATFORM` (Compose often sets
`linux/amd64`), pulls host-arch `kindest/node:v1.37.0` (`linux/arm64` on
Apple Silicon), and runs `kind create cluster --image` with no config
file. It does not patch CoreDNS. `task cluster:down` deletes that
cluster. Override with `KIND_CLUSTER_NAME` / `KIND_NODE_IMAGE`. kind CLI
must be **v0.33.0+** for that node image. Secrets
(`NEXTAUTH_SECRET`, `JWT_SECRET_KEY`, DB and admin passwords) belong in a
Secret, not a ConfigMap. Call Helm `required` in templates, not in
`values.yaml`. Keep `JWT_SECRET_KEY` commented out in `.env.example` so
`helm:up` fails closed (an empty `JWT_SECRET_KEY=` is exported by Task and
breaks source-run Management). Do not pin a container `platform` on the DB
chart. Omit empty `storageClassName`. DB `podSecurityContext.fsGroup` is
999; leave the image entrypoint as root. Mount `02-init-multi-db.sh` with
`subPath`. `deploy/helm/ioc-scale-db/files/` holds
symlinks to `deploy/scripts/{init-multi-db,ensure-databases}.sh`, which are
the only copies (Helm follows them and `helm package` inlines them); edit
the scripts, never the links. `task helm:lint` and CI `test -L` the links
so a plain-file copy cannot return. cf-mgmt has no initContainer. cfn
adds `wait-for-mgmt` only when `mgmt.waitForReady` is true (`helm:up`).
StatefulSet Ready is `pg_isready` only and does **not** prove `cfn_mgmt` /
`cfn_audit` exist. On a fresh volume the init script creates them before
the pod is Ready. The ensure-databases Job is a `post-install` hook, which
Helm runs only after `--wait` succeeds, so it repairs a reused volume
afterwards and gates nothing. A reused volume missing `cfn_mgmt` makes
Management never Ready and the install times out: delete the PVC. Long
startupProbes cover Alembic (mgmt) and migrate+register (cfn). Both use
`Recreate`. Timeouts for db/mgmt/cfn are 10m. `helm:down` keeps the
Postgres PVC (`data-ioc-scale-db-0`); delete it before reinstalling with a
different `IOC_SCALE_DB_PASSWORD`.
Default in-cluster URLs: `http://cf-mgmt:9000`, `http://cfn:9002`. Apply
`HELM_MGMT_INTERNAL_URL` / `HELM_CFN_URL` only when set. Pass the same
`CFN_NAME` (`My Cognition Fabric Node`) to **both** the cfn and cf-mgmt
charts; Management compares it for Default Workspace. Template CE uses
`HELM_TEMPLATE_CE_CFN_URL` (default `http://cfn:9002`), not `HELM_CFN_URL`.
Always pass `cognitionStore.url` on `helm:template-ce:up` (empty omits the
env). `task helm:template-ce:pf` is `8082:8081` so it does not collide with
Compose SCOPE on 8081. Omit `CFN_IP` so the pod IP is auto-detected. CFN
image uid is 1000, not 1001. On kind, any remaining host-gateway URL must
use `getent ahostsv4`, not `getent hosts`. Prefer in-cluster Template CE
so CFN dials Service DNS `template-ce` (health `8081`, image uid 1001).
Omit `COGNITION_STORE_URL` unless `HELM_COGNITION_STORE_URL` is set. Empty
`ce.advertisedHost` uses the chart fullname. In-cluster SCOPE
([chart](https://github.com/ioc-project/scope/tree/main/deploy/k8s/charts/scope),
namespace `scope`) talks to `ioc-scale-db.default.svc.cluster.local` /
`cognition_store`; Template CE uses
`HELM_COGNITION_STORE_URL=http://scope-api.scope.svc.cluster.local:8000`.
SCOPE gateway Service is `svc/scope`. Compose Demo CE still needs a
host-gateway `health_url` from an in-cluster CFN pod (kind:
`getent ahostsv4`); that hybrid is not a verify gate. Do not document
unwired Compose `CFN_POSTGRES_*` env vars.

**Why:** Compose already lives in `deploy/` ([ADR 0004](../decisions/0004-include-deployment-in-monorepo.md)).
The application subcharts (`cf-mgmt`, `cfn`, `cf-ui`) stay unpacked so they
need no `helm dependency build` and no packed `.tgz`. `ioc-scale-db` is the
exception: it is released as its own chart, so the parent downloads the
published package (`helm dependency update`) instead of embedding a copy.
Empty default URLs must fail closed so the browser never receives in-cluster DNS.
`GET /api/config` `apiBaseUrl` is sourced only from
`NEXT_PUBLIC_CFN_UI_API_BASE_URL`; do not fall back to `CFN_UI_API_BASE_URL`.
`cf-ui/app/api/config/route.ts` is `force-dynamic` so it reads the runtime
value. Do not set `NEXT_PUBLIC_CFN_UI_API_BASE_URL` at image build: Next
would inline it and ignore Helm `mgmt.publicUrl`. That split is documented
in `cf-ui/README.md`.
Per-chart tasks keep `--set-string` from one task from wiping another.

Release the parent, `ioc-scale-db` and `template-ce` charts to
`oci://ghcr.io/ioc-project/charts`, each from its own
`helm/<chart>/vX.Y.Z` tag (`.github/workflows/release-helm-charts.yaml`).
They are versioned independently, and the tag version must equal that
chart's `Chart.yaml` `version` because `helm push` overwrites an existing
version. Release `ioc-scale-db` first: the parent's dependency `version` is
exact, so the parent's lint, CI and release fail with `not found` until that
version is in the registry. To ship a new database chart, bump `ioc-scale-db`,
release it, then bump the parent's dependency `version` and release the
parent. Keep the other subcharts' `repository:` empty: a `file://charts/<name>`
repository makes `helm dependency update` repackage them as `.tgz` beside the
unpacked directories and the package then holds each twice. Do not push
`cf-mgmt`, `cfn` or `cf-ui` separately. The `ioc-scale-db` package must be
public for unauthenticated `helm dependency update`.

**Evidence:** Issues #175–#178 and #206, PR #204, `deploy/helm/README.md`,
`cf-ui/README.md`, `cf-ui/app/api/config/route.ts`, `task helm:up`, and
`task cluster:up`.

**Revisit when:** `cf-mgmt`, `cfn` or `cf-ui` needs its own published version
(as `ioc-scale-db` has), local changes to `ioc-scale-db` need to be tried in
the parent before release (it only resolves the published chart), restricted
PodSecurity blocks the DB root entrypoint, or Demo CE / Enforcement join the
cluster.
