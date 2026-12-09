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

- Go 1.25.9+
- Docker (for building images and local integration tests)
- [Task](https://taskfile.dev/) (for local integration tests)
- [uv](https://docs.astral.sh/uv/getting-started/installation/) (tested with 0.13.7; selects/provisions Python 3.11.x for `make docs-check`)
- [swag v1.16.6](https://github.com/swaggo/swag) (for API docs generation)
- [protoc 35.1](https://github.com/protocolbuffers/protobuf/releases/tag/v35.1) (for regenerating gRPC code)

### Setup

```bash
# Clone the repo
git clone https://github.com/ioc-project/cognition-fabric.git
cd cognition-fabric/cfn

# Install dependencies
go mod download

# Install swag for API docs
go install github.com/swaggo/swag/cmd/swag@v1.16.6
export PATH="$(go env GOPATH)/bin:$PATH"
```

### Make Commands

| Command | Description |
|---------|-------------|
| `make test` | Run unit tests with coverage |
| `task test:integration` | Run process-level integration tests (starts throwaway Postgres; requires Docker) |
| `make lint` | Check code formatting and run `go vet` |
| `make fmt` | Auto-fix code formatting |
| `make docs` | Generate OpenAPI docs from code annotations |
| `make docs-check` | Verify API docs are up-to-date |
| `make proto` | Generate CE and Enforcement Go bindings |
| `make proto-check` | Verify gRPC code is up-to-date |
| `make build` | Build Docker image |
| `make run` | Run service locally |
| `make clean` | Remove Docker image |

`task test:integration` does not call `task infra:up`. Locally it starts a throwaway Postgres 17 container on `127.0.0.1:55432` via `test/integration/compose.yaml`. GitHub Actions supplies Postgres as a job service and sets `INTEGRATION_SKIP_DB=true`. Management, CEs, and the Enforcement Proxy are mocked by the suite. `make test` and `task test` do not run this suite (`//go:build integration`).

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
4. Run `make docs` to regenerate API docs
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

Use protoc **35.1**, protoc-gen-go **v1.36.12** and protoc-gen-go-grpc **v1.6.2**
to reproduce the checked-in CE and Enforcement Go bindings. Download protoc
for your platform from the
[35.1 release](https://github.com/protocolbuffers/protobuf/releases/tag/v35.1)
and add its `bin` directory to PATH. Other versions can produce different generated
headers and fail the freshness check without a contract change.

```bash
# Install protoc plugins (one-time setup)
go install google.golang.org/protobuf/cmd/protoc-gen-go@v1.36.12
go install google.golang.org/grpc/cmd/protoc-gen-go-grpc@v1.6.2
export PATH="$(go env GOPATH)/bin:$PATH"

# Confirm the compiler, generate code, then check freshness
protoc --version # libprotoc 35.1
make proto
make proto-check
```

`proto-check` compares generated Go filenames and contents against temporary
output without changing the working tree. Template CE bindings
are checked with its locked Python generator. Every active binding is generated
directly from canonical `api/` protos; no active proto copies remain in samples.
Use the pinned protoc executable on PATH (or an absolute executable path in
`PROTOC`). CI runs these checks before image builds or publication.

### Code Style

- Run `make fmt` before committing to fix formatting
- Run `make lint` to check for issues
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

Enforcement opts into policy context on its existing Management MAS read. CFN
validates that snapshot, filters REST-managed assignments by effective protocol,
direction and exact typed MAS endpoints, then sends a presence-bearing policy
selection with complete policy objects and matching exceptions. CFN audit stores
selected IDs, status and the assignment filtering scope, including group names
at selection time. Policy definitions and group membership lists are excluded. Upgrade Management before this CFN; missing
or invalid context is an operational failure even for LLM/unknown protocols.
[Selection semantics, limits and CE adoption](../api/ce/docs/policy-selection.md)
cover empty/unresolved selections and legacy CE compatibility. The
[policy UI](../cf-ui/README.md#policies) manages the same resources; content evaluation remains CE-owned.
