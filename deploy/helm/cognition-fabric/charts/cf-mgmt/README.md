# cf-mgmt

Management subchart. Local install is `task helm:mgmt:up` after
`task helm:db:up --wait`. Do not install the umbrella in the same
namespace.

Default `cfn.url` is in-cluster `http://cfn:9002`. Set `HELM_CFN_URL` only
for leftover Compose CFN. Postgres is `ioc-scale-db` / `cfn_mgmt`.

Operator steps: [`../../../README.md`](../../../README.md).
