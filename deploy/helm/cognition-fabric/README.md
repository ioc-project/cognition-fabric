# cognition-fabric (umbrella)

Umbrella chart for Cognition Fabric application components: `ioc-scale-db`,
`cf-mgmt`, `cfn`, and `cf-ui`.

Local `task helm:up` installs each unpacked subchart as its **own Helm
release**. Use this umbrella for `helm lint` / `helm template` only. Do not
also `helm upgrade` it in the same namespace (`fullnameOverride` would
collide).

Not in this umbrella:

- **Template CE** — standalone chart at [`../template-ce/`](../template-ce/)
  (`task helm:template-ce:up`)
- **SCOPE** — Helm chart in the SCOPE repository
- **Demo CE** and **Enforcement** — Compose (`task deploy:up`)

Operator steps, values, and port-forwards: [`../README.md`](../README.md).
Post-install notes: [`templates/NOTES.txt`](templates/NOTES.txt).
