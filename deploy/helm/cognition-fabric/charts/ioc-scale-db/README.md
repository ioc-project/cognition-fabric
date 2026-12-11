# ioc-scale-db

PostgreSQL subchart (AgensGraph image). Local install is `task helm:up`
(parent chart) or `task helm:db:up` for a partial install. First boot creates `cfn_mgmt`, `cognition_store`
(in-cluster SCOPE API), and `cfn_audit`.

SCOPE is not this chart
([chart](https://github.com/ioc-project/scope/tree/main/deploy/k8s/charts/scope)).
Point a SCOPE API at `ioc-scale-db.default.svc.cluster.local` and database
`cognition_store`.

Operator steps: [`../../../README.md`](../../../README.md).
