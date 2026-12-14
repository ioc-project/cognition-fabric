# ioc-scale-db

PostgreSQL chart (AgensGraph image). It is released on its own
(`oci://ghcr.io/ioc-project/charts/ioc-scale-db`, tag `helm/ioc-scale-db/vX.Y.Z`)
and is a dependency of the `cognition-fabric` parent chart. Local install is
`task helm:up` (parent chart) or `task helm:db:up` for a partial install. First
boot creates `cfn_mgmt`, `cognition_store` (in-cluster SCOPE API), and
`cfn_audit`.

`files/*.sh` are symlinks to [`deploy/scripts/`](../../scripts/); edit the
scripts there. `helm package` inlines them.

SCOPE is not this chart
([chart](https://github.com/ioc-project/scope/tree/main/deploy/k8s/charts/scope)).
Point a SCOPE API at `ioc-scale-db.default.svc.cluster.local` and database
`cognition_store`.

Operator steps: [`../README.md`](../README.md).
