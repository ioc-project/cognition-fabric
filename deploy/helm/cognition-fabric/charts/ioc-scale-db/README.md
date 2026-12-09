# ioc-scale-db

PostgreSQL subchart (AgensGraph image). Local install is
`task helm:db:up`. First boot creates `cfn_mgmt`, `cognition_store`
(in-cluster SCOPE API), and `cfn_audit`.

SCOPE is not this chart. Point a SCOPE API at
`ioc-scale-db.default.svc.cluster.local` and database `cognition_store`.

Operator steps: [`../../../README.md`](../../../README.md).
