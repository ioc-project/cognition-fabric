# cf-ui

Management UI subchart. Local install is `task helm:ui:up` (or
`task helm:up`), not the umbrella.

The UI pod talks to Management at `http://cf-mgmt:9000`. The browser uses
`mgmt.publicUrl` (never in-cluster DNS). Sample Template CE is
`task helm:template-ce:up`. SCOPE is a separate Helm install. Demo CE
stays on Compose.

Operator steps: [`../../../README.md`](../../../README.md).
