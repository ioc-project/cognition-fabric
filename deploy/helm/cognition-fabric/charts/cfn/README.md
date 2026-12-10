# cfn

Cognition Fabric Node subchart. Local install is `task helm:up` (parent
chart) or `task helm:cfn:up` after Management is Ready. Registration fatals
if Management is down. `task helm:up` sets `mgmt.waitForReady=true` so an
initContainer waits for Management `/health` before CFN starts.

HTTP is ClusterIP `:9002`. gRPC for host NOA or Enforcement is `:9003`
(`kubectl port-forward svc/cfn 9003:9003`). Sample Template CE is
`task helm:template-ce:up`. SCOPE is a separate Helm install
([chart](https://github.com/ioc-project/scope/tree/main/deploy/k8s/charts/scope)).
Demo CE stays on Compose. `CFN_NAME` must match Management.

Operator steps: [`../../../README.md`](../../../README.md).
