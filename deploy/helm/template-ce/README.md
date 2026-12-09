# template-ce

Standalone Helm chart for the Python Template CE sample. It is **not** an
umbrella subchart and is **not** installed by `task helm:up`.

Install after CFN is Ready:

```bash
task helm:cfn:up
task helm:template-ce:up
```

The CE registers at `http://cfn:9002` and advertises ClusterIP
`template-ce` (gRPC `50051`, health `8081`). Prefer this over Compose
Template CE so an in-cluster CFN pod can resolve the CE.

For in-cluster SCOPE, set `HELM_COGNITION_STORE_URL` to
`http://scope-api.scope.svc.cluster.local:8000` before install (or upgrade
the release). Omit it if SCOPE is not installed.

```bash
task helm:template-ce:pf   # 8082:8081
task helm:template-ce:down
```

Operator steps and values: [`../README.md`](../README.md). Post-install
notes: [`templates/NOTES.txt`](templates/NOTES.txt).
