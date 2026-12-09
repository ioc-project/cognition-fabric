# NOA A2A trip planner

This sample runs a moderator, three specialist agents, and an MCP tool server.
The Enforcement Proxy intercepts HTTP A2A, MCP, and model gateway requests,
asks CFN for decisions, and sends the resulting audit records to CFN.

The application source and dependency lock were adapted from an earlier NOA
Trip Planner A2A sample. This copy is maintained under the project's
[Apache 2.0 license](../../LICENSE.md); the
[third-party notices](../../THIRD-PARTY-NOTICES) list its dependencies.
This checkout supplies the container build, CF onboarding declaration, and
deployment configuration.

## Run with CF

Follow the [local setup](../../dev/README.md#noa-onboarding-and-proxy-mode)
to start CF and onboard [the NOA MAS](mas/README.md). In root `.env`, set
`AI_GATEWAY_BASE_URL` to your OpenAI-compatible Chat Completions base URL,
`AI_GATEWAY_API_KEY` to the provider credential, and `NOA_LLM_MODEL` to the
provider's tool-capable model name. From the monorepo root, run
`task run:full-mas`. The task builds the app from this directory and pulls
the Proxy sidecar, Wasm module, operator, and MCP ingress guard from GHCR.
The API listens on `http://127.0.0.1:8125` by default.

```bash
curl --fail http://127.0.0.1:8125/ready
curl --fail http://127.0.0.1:8125/ask \
  -H 'Content-Type: application/json' \
  -d '{"question":"Show me train schedules from Luminos to Celestia."}'
```

NOA's coordinator and agent traces use `application_id=noa-trip-planner-mas`,
set in [the Observe setup](src/noa_trip_planner/observability.py). The
onboarding declaration records this existing tracing ID. The MCP tool server
separately uses `noa-trip-planner-mcp`; the MAS `application_id` maps the
coordinator/agent application. `NOA_MAS_ID` in root `.env` is the CF-assigned
UUID used by the Proxy and does not configure tracing. See [the two identity
options](mas/README.md#match-the-mas-to-its-telemetry) to choose between tracing
under a CF UUID and retaining an existing tracing ID.

Use `task noa:status` and `task proxy:logs` to inspect the runtime.
Run `task test:noa` from the monorepo root to run the application tests.

## Published image

The [CI image matrix](../../.github/workflows/ci.yaml)
publishes `ghcr.io/ioc-project/noa-trip-planner-a2a` for `linux/amd64` and
`linux/arm64` after all CI checks pass, including the NOA tests and image smoke
check. Pushes to `main` publish `latest` and `YYYY-MM-DD-<short-commit>` tags.
Manual CI runs publish only `ci-<short-commit>`; pull requests build an AMD64
image without publishing. NOA has no component release. Publishing uses
`GITHUB_TOKEN` and does not require Vault secrets.
