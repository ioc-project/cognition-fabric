# cf-ui

Management UI subchart. Local install is `task helm:up` (parent chart) or
`task helm:ui:up` for a hybrid or partial install. Do not mix those in the
same namespace.

The UI pod talks to Management at `http://cf-mgmt:9000`. The browser uses
`mgmt.publicUrl` (never in-cluster DNS). Sample Template CE is
`task helm:template-ce:up`. SCOPE is a separate Helm install
([chart](https://github.com/ioc-project/scope/tree/main/deploy/k8s/charts/scope)).
Demo CE stays on Compose.

Operator steps: [`../../../README.md`](../../../README.md).
