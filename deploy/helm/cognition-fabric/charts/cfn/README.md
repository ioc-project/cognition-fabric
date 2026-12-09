# cfn

Cognition Fabric Node subchart. Local install is `task helm:cfn:up` after
Management is Ready. Registration fatals if Management is down.

HTTP is ClusterIP `:9002`. gRPC for host NOA or Enforcement is `:9003`
(`kubectl port-forward svc/cfn 9003:9003`). Sample Template CE is
`task helm:template-ce:up`. SCOPE is a separate Helm install. Demo CE
stays on Compose.

Operator steps: [`../../../README.md`](../../../README.md).
