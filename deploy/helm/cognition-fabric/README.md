# cognition-fabric

Parent chart for Cognition Fabric application components: `ioc-scale-db`,
`cf-mgmt`, `cfn`, and `cf-ui`. Local install is one Helm release:

```bash
task helm:up
```

That is namespace `${HELM_NAMESPACE:-default}` and release
`${HELM_RELEASE:-cognition-fabric}`. Stop with `task helm:down`. CFN waits
for Management (`cfn.mgmt.waitForReady`) before it registers. Do not also
run `task helm:db:up` / `helm:mgmt:up` / `helm:cfn:up` / `helm:ui:up` in the
same namespace (`fullnameOverride` would collide). Those tasks are for
hybrid or partial installs.

The `ioc-scale-db` subchart is the local `deploy/helm/ioc-scale-db` chart
(`file://../ioc-scale-db`), and the version in `Chart.yaml` must equal that
chart's `version`. `task helm:up` packs it; with plain Helm run
`helm dependency update` first.

Equivalent Helm (pass secrets; do not commit them):

```bash
helm dependency update deploy/helm/cognition-fabric
helm upgrade --install cognition-fabric deploy/helm/cognition-fabric \
  --namespace default --create-namespace --wait --timeout 10m \
  --set-string ioc-scale-db.auth.username="$IOC_SCALE_DB_USER" \
  --set-string ioc-scale-db.auth.password="$IOC_SCALE_DB_PASSWORD" \
  --set-string cf-mgmt.postgres.username="$IOC_SCALE_DB_USER" \
  --set-string cf-mgmt.postgres.password="$IOC_SCALE_DB_PASSWORD" \
  --set-string cf-mgmt.auth.adminPassword="$ADMIN_USER_PASSWORD" \
  --set-string cf-mgmt.auth.jwtSecret="$JWT_SECRET_KEY" \
  --set-string cfn.postgres.username="$IOC_SCALE_DB_USER" \
  --set-string cfn.postgres.password="$IOC_SCALE_DB_PASSWORD" \
  --set-string cf-ui.auth.secret="$NEXTAUTH_SECRET"
```

Not in this chart:

- **Template CE** — standalone chart at [`../template-ce/`](../template-ce/)
  (`task helm:template-ce:up`)
- **SCOPE** — [Helm chart in ioc-project/scope](https://github.com/ioc-project/scope/tree/main/deploy/k8s/charts/scope)
- **Demo CE** and **Enforcement** — Compose (`task deploy:up`)

Operator steps, values, and port-forwards: [`../README.md`](../README.md).
Post-install notes: [`templates/NOTES.txt`](templates/NOTES.txt).
