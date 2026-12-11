# cf-mgmt

Management subchart. Local install is `task helm:up` (parent chart) or
`task helm:mgmt:up` after `task helm:db:up` finishes. Do not mix those in the
same namespace.

Default `cfn.url` is in-cluster `http://cfn:9002`. Set `HELM_CFN_URL` only
for leftover Compose CFN. `cfn.name` must match the CFN chart (`CFN_NAME`,
default `My Cognition Fabric Node`). Postgres is `ioc-scale-db` / `cfn_mgmt`.

Operator steps: [`../../../README.md`](../../../README.md).
