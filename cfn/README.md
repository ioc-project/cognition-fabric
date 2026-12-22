# Cognition Fabric Node

**Cognition Fabric Node (CFN)** — the central orchestration plane for Cognition Fabric.

Part of the **Cognition Fabric for Scaling** area within the **Internet of Cognition (IoC)** BHAG.

## What is CF?

Multi-agent systems generate rich cognitive signals — traces, trajectories, findings — but need
a fabric to route those signals to Cognition Engines (CEs) that act on them. CF is that fabric.

CF provides:

- **Two-tier CF API surface** — Enforcing for runtime decisions and Active for planned MAS engagement.
- **CE routing** — route enforcement evaluations; CE chaining is planned
- **SCOPE integration** — CEs read evidence directly from SCOPE and use the Cognition Store for findings.

## Architecture

![CF High Level Architecture](../docs/assets/CF_high_level_architecture.png)

This historical concept diagram uses older API labels. See the
[current architecture](../docs/architecture.md) for runtime boundaries
and API ownership.

## Key contracts

| Contract | Direction | Purpose |
|----------|-----------|---------|
| `ioc.cf.enforcement.v1.Enforcement/GetDisposition` | Enforcement Proxy → CF | Enforcing API — dispositions (allow/block) |
| Active API (planned) | CEs → CF | Direct MAS engagement |

## Focus areas

| Area | Description |
|------|-------------|
| **SCOPE integration** | SCOPE provides the Analytics APIs and currently hosts the Cognition Store API. |
| **Two-tier CF API surface** | Enforcing APIs and planned Active APIs |
| **CE support** | Routing of Cognition Engines across the fabric; CE chaining is planned |
| **L9 interaction with MAS** | Active and enforcing modes of L9 interaction |

## Consumers

- **CASA CE** — publishes and reads findings through the Cognition Store
- **Detective Investigations CE** — uses Cognition Store findings, with Active APIs and CE chaining planned
- **GATS CEs** — Enforcing tier dispositions
- **Security Detections CE** — queries SCOPE's Analytics APIs directly
- **Enforcement Proxy** — executes enforcement in-path via `ioc.cf.enforcement.v1`

## Documentation

| Document | Description |
|----------|-------------|
| [`docs/architecture.md`](../docs/architecture.md) | Architecture of record |
| [`docs/dependencies.md`](../docs/dependencies.md) | Project dependencies and relationships |
| [`docs/glossary.md`](../docs/glossary.md) | Term definitions |
| [`docs/decisions/`](../docs/decisions) | Curated Architecture Decision Records (ADRs) |
| [`docs/target-architecture.md`](../docs/target-architecture.md) | Longer-term target architecture |
| [`docs/agent-ledger/`](../docs/agent-ledger/README.md) | Agent working guidance |
| [`dev/README.md`](../dev/README.md) | Local CF source workflow and cross-repository checks |
| [`docs/specs/`](../docs/specs) | Behavioral specifications |

CF-owned timestamps are stored as UTC instants and returned as RFC 3339 strings
with `Z`; the UI applies display formatting. CE-supplied timestamp strings and
opaque evidence retain their existing meaning and capture rules. See the
[timestamp contract](../docs/specs/utc-timestamps.md).

## Development

### Prerequisites

- Go 1.25.9+ and its matching `gofmt` on PATH (the root `go.work` requirement)
- Docker with Compose 2.24.4+ (for infrastructure, image builds and process integration tests)
- [Task v3](https://taskfile.dev/docs/installation) (for development, checks and local integration tests)
- [uv](https://docs.astral.sh/uv/getting-started/installation/) (tested with 0.13.7; selects/provisions Python 3.11.x for `task cfn:docs:check` and supports the shared Go/Python binding tasks)
- [swag](https://github.com/swaggo/swag) v1.16.6 (module version, for API docs generation)
- [protoc 35.1 and pinned Go plugins](../api/README.md#install-the-protobuf-tools) (for regenerating gRPC code)

### Setup

```bash
# Clone the repo
git clone https://github.com/ioc-project/cognition-fabric.git
cd cognition-fabric/cfn

# Install dependencies
go mod download

# Install swag for API docs
GOBIN="$HOME/.local/bin" go install github.com/swaggo/swag/cmd/swag@v1.16.6
export PATH="$HOME/.local/bin:$PATH"
```

The [fresh-checkout guide](../dev/README.md#layout-and-prerequisites) includes
this generator and the other shared development prerequisites.

### Task commands

Run these commands from the monorepo root.

| Command | Description |
|---------|-------------|
| `task cfn:test` | Run unit tests with coverage |
| `task test:integration` | Run process-level integration tests (starts throwaway Postgres; requires Docker) |
| `task cfn:lint` | Check code formatting and run `go vet` |
| `task cfn:fmt` | Auto-fix code formatting |
| `task cfn:docs` | Generate OpenAPI docs from code annotations |
| `task cfn:docs:check` | Verify API docs are up-to-date |
| `task cfn:proto` | Generate CE and Enforcement Go bindings |
| `task cfn:proto:check` | Verify gRPC code is up-to-date |
| `task cfn:build` | Build Docker image |
| `task cfn:run` | Run standalone CFN with caller-provided configuration |
| `task cfn:clean` | Remove Docker image |

`task test:integration` does not call `task infra:up`. Locally it starts a throwaway Postgres 17 container on `127.0.0.1:55432` via `test/integration/compose.yaml`. GitHub Actions supplies Postgres as a job service and sets `INTEGRATION_SKIP_DB=true`. Management, CEs, and the Enforcement Proxy are mocked by the suite. `task cfn:test` and `task test` do not run this suite (`//go:build integration`).

`cfn:run` is the low-level Go runner and defaults to `CGO_ENABLED=0`.
Use `task run:cfn` below for the guarded local workflow and its local database
settings. `GO_BUILD_ENV` accepts whitespace-separated `VAR=value` prefixes.
CFN Tasks support `GO`, `PYTHON` and `SWAG` tool overrides; image build/clean use
`IMAGE_NAME`, `IMAGE_TAG` and `BUILD_VERSION` (default tag `latest`). For example,
`task cfn:build IMAGE_TAG=my-test` builds without publishing. Shell overrides
beat root dotenv settings. Lint/test/generation checks do not require root `.env`.

### Running Locally

Configure root `.env` from [`.env.example`](../.env.example) and start infrastructure and
Management as described in the [local workflow](../dev/README.md). Then, from
the repository root:

```bash
task run:cfn
```

### Environment Variables

User settings live in root `.env`, based on the CFN section of
[`.env.example`](../.env.example). The root launcher supplies database settings,
local service addresses and listener ports. The table below records standalone
service fallbacks; root tasks select the local-mode addresses and ports.

| Variable | Description | Service fallback |
|----------|-------------|---------|
| `MGMT_URL` | Management plane base URL | `http://localhost:9000` |
| `CFN_NAME` | Name for this CFN instance | `cfn-local` |
| `CFN_IP` | Advertised IP address (auto-detected if not set) | (auto) |
| `APP_PORT` | HTTP server port | `9002` |
| `GRPC_PORT` | gRPC server port (Enforcement API) | `9003` |
| `HEARTBEAT_INTERVAL_SECONDS` | Interval of CFN's own heartbeat to the mgmt plane (not CE health) | `10` |
| `CE_PROBE_TIMEOUT_SECONDS` | Timeout (seconds, max 10) for the health probe CFN performs against a CE `health_url`, read once at startup | `1` |
| `CE_ENFORCEMENT_TIMEOUT_SECONDS` | Timeout (seconds, max 600) for the enforcement call CFN makes to a CASA CE; raise it for a CE that holds a call until its verdict is ready; also raise the Proxy's `CF_ENFORCEMENT_TIMEOUT` (default `2s`), or it cancels the call first; read once at startup | `30` |

### Project Structure

```
../api/            # Canonical proto contracts and generated API bindings
cmd/cfn/           # Application entrypoint
pkg/
  app/             # HTTP and gRPC handlers, application logic
    httpapi/       # HTTP request/response DTOs
  client/
    casa/          # CASA CE HTTP client
    http/          # Generic HTTP client with retries
  tools/
    easyhttp/      # HTTP router and helpers
    logger/        # Structured logging (zap)
docs/api/          # Generated OpenAPI specification
```

### Adding New HTTP Endpoints

1. Add DTOs in `pkg/app/httpapi/<feature>/dto.go` with Swagger annotations
2. Add handler in `pkg/app/handlers_<feature>.go` with Swagger annotations
3. Register route in `pkg/app/app.go` `initializeRoutes()`
4. Run `task cfn:docs` to regenerate API docs
5. Add tests in `pkg/app/handlers_<feature>_test.go`

### gRPC Enforcement API

The CFN exposes a gRPC Enforcement API on port 9003 (configurable via `GRPC_PORT`).

**Proto definition:** `../api/enforcement/proto/enforcement/v1/enforcement.proto`

**Service:** `ioc.cf.enforcement.v1.Enforcement`

| Method | Description |
|--------|-------------|
| `GetDisposition` | Returns disposition (allow/block) for an L9 interaction |
| `AppendAuditRecord` | Commits a finalized Proxy audit record with an idempotent receipt |

See the [Proxy audit contract](../api/enforcement/docs/proxy-audit-ingestion.md) for record
variants, size limits, error/receipt semantics, common outcome filtering and rollout.

**Testing with grpcurl:**

```bash
# Install grpcurl if needed
brew install grpcurl

# Call the GetDisposition endpoint
grpcurl -plaintext -d '{
  "payload": {
    "mas_id": "your-mas-uuid",
    "source_agent_id": "agent-1",
    "destination_id": "agent-2",
    "trace_id": "11111111111111111111111111111111",
    "span_id": "2222222222222222",
    "protocol": "INTERACTION_PROTOCOL_A2A",
    "direction": "DIRECTION_REQUEST"
  }
}' localhost:9003 ioc.cf.enforcement.v1.Enforcement/GetDisposition
```

Optional protocol and destination metadata are described in the existing
[Enforcement contract](../api/enforcement/docs/proxy-audit-ingestion.md#protocol-and-destination-metadata)
and [CE request notes](../api/ce/docs/ce-evaluation-response.md#request-metadata).
For omitted/zero protocol, CFN infers A2A or MCP from an exact destination match
in the already-fetched MAS agent/MCP inventories and uses that value in the CE
request and its own audit. Known explicit protocols take precedence. Unknown or
ambiguous destinations stay unspecified, without an additional Management lookup.
Missing or malformed inventory or policy context fails before CE invocation;
see [policy selection](../api/ce/docs/policy-selection.md#management-snapshot-and-freshness).
Proxy audit evidence is stored without reclassifying its protocol.

Optional `direction` is UNSPECIFIED (0), REQUEST (1) or RESPONSE (2). CFN always
assigns the CE direction, mapping omission/zero/unknown values to UNSPECIFIED
without inference. Responses keep the initiating caller/callee IDs; CFN does
not swap them. CFN audit includes known direction as `request`/`response`;
optional Proxy audit direction retains the original producer value and presence.

**Regenerating gRPC code:**

Follow the [protobuf tool setup](../api/README.md#install-the-protobuf-tools)
to install protoc **35.1**, protoc-gen-go **v1.36.12** and protoc-gen-go-grpc
**1.6.2** from their public sources. The guide covers compiler archives,
user-level installation and version checks. Other versions can produce different
generated headers and fail the freshness check without a contract change.

```bash
# Confirm the compiler, generate code, then check freshness
protoc --version # libprotoc 35.1
task cfn:proto
task cfn:proto:check
```

`task cfn:proto:check` compares generated Go filenames and contents against temporary
output without changing the working tree. Template CE bindings
are checked with its locked Python generator. Every active binding is generated
directly from canonical `api/` protos; no active proto copies remain in samples.
Use the pinned protoc executable on PATH (or an absolute executable path in
`PROTOC`). CI runs these checks before image builds or publication.

### Code Style

- Run `task cfn:fmt` before committing to fix formatting
- Run `task cfn:lint` to check for issues
- CI will fail if code is not properly formatted

## License

This project is licensed under the Apache License, Version 2.0 - see the [LICENSE.md](../LICENSE.md) file for full details.

Copyright (c) 2026 Cisco Systems, Inc. and its affiliates. All rights reserved.

Licensed under the Apache License, Version 2.0 (the "License"); you may not use this file except in compliance with the License. You may obtain a copy of the License at:

http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the specific language governing permissions and limitations under the License.

## Third-Party Notices

This project uses third-party open source components. See [THIRD-PARTY-NOTICES](../THIRD-PARTY-NOTICES) for copyright and license information.

## Runtime policy selection

CFN selects REST-managed assignments; policy content evaluation remains CE-owned.
The [policy selection contract](../api/ce/docs/policy-selection.md) defines
freshness, filtering, failure precedence, delivery, bounded audit and upgrades.
Use the [policy UI](../cf-ui/README.md#policies) or REST APIs to manage configuration.

### Policy processing benchmarks

After the Go setup above, run from the monorepo root:

```bash
go -C cfn test ./pkg/policy -run '^$' -bench '^BenchmarkPolicyProcessing$' -benchmem
```

The benchmark covers the shared REST fixture, 128 assignments, and a context near
the size limit with 128 groups and long runtime IDs. It reports allocations and
context bytes for decoding alone and for decoding, selection and CE request
serialization together. Fixture setup is outside the measurement. Management
network/database time, CE execution and audit persistence are excluded. Compare
results on the same runner before changing parsing or freshness behavior.
