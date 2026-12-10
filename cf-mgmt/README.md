# Internet of Cognition (IOC) - Cognition Fabric Node (CFN) Management Backend Service

[![Docker](https://img.shields.io/badge/docker-ghcr.io-blue?logo=docker)](https://github.com/orgs/ioc-project/packages/container/package/ioc-scale-cf-mgmt-svc)

IoC CFN Management Backend Service - FastAPI backend for workspaces, users, API keys, Cognitive Fabric Nodes, and Multi-Agentic Systems

The [policy management REST guide](../api/mgmt/docs/POLICIES.md) documents the
workspace policies, global defaults and MAS agent groups, assignments and scoped exceptions.
Apply migration `policy_management_0012` before using these APIs. CFN consumes current configuration through an opt-in coherent MAS snapshot and
attaches selected policies to CE requests. The [policy UI](../cf-ui/README.md#policies) manages the same resources. MAS creation can also declare initial agent groups.

## Prerequisites

- [uv](https://docs.astral.sh/uv/getting-started/installation/), tested with **0.13.7**.
  On macOS/Linux: `curl -LsSf https://astral.sh/uv/0.13.7/install.sh | sh`.
  Follow the installer's PATH instructions, then check `uv --version`.
- Python 3.11 or newer (below Python 4); uv provisions the default **3.11.x**
  interpreter using this component's `.python-version`. System Python is independent.
- [Docker Desktop](https://docs.docker.com/get-docker/) on macOS/Windows, or
  [Docker Engine](https://docs.docker.com/engine/install/) on Linux, for the
  standalone PostgreSQL setup below. Shared-stack flows require Docker Compose
  **2.24.4+**, matching the [root workflow prerequisites](../dev/README.md#layout-and-prerequisites).
  Verify with `docker version` and, for shared-stack flows, `docker compose version`.
  On Windows, use [Docker Desktop's WSL2 backend/integration](https://docs.docker.com/desktop/features/wsl/)
  and run the shell examples inside WSL2; Docker is not installed with uv.
- [Task v3](https://taskfile.dev/docs/installation) for the shared stack and component task commands:
  - **macOS**: `brew install go-task`
  - **Linux**: `apt install task`, `dnf install go-task`, or `snap install task --classic`
  - **Cross-platform**: `npm install -g @go-task/cli`
  - **Go users**: `go install github.com/go-task/task/v3/cmd/task@latest`
  - **Manual install**: `sh -c "$(curl --location https://taskfile.dev/install.sh)" -- -d -b ~/.local/bin`

Use the [shared prerequisite guide](../dev/README.md#layout-and-prerequisites)
for host-tool setup. `uv sync --locked` installs Management's runtime and
development tools, including Alembic, pytest, Black and Flake8.

### Shared-stack environment configuration

For the shared stack, use the repository root's [`.env.example`](../.env.example), which groups shared
and component settings in commented sections. Follow the
[local workflow](../dev/README.md#configuration) to configure the stack.

From the repository root, create `.env`:

```bash
cp .env.example .env
```

Edit that root `.env` with your configuration values. Root tasks derive
Management's database connection from the shared PostgreSQL settings.

### Dependencies for the Relational DB

`task infra:up` provides PostgreSQL in Docker. `task run:cfn-mgmt` applies
Alembic migrations using the locked uv environment. See the
[database setup](src/server/database/relational_db/README.md).

## Quick Start

### Standalone Management with public PostgreSQL

This path needs uv and Docker, without SCOPE images or private gateway settings.
Start the setup from the repository root; the first command enters `cf-mgmt/`.
Do not create `cf-mgmt/.env`:
the application historically loads it with override enabled. The commands disable
dotenv loading and clear Alembic's higher-priority database URL override.

```bash
cd cf-mgmt
test ! -e .env || { echo 'Remove or rename .env in cf-mgmt before continuing.' >&2; false; }
```

If the check fails, rename the component `.env` file and rerun the check before
continuing. From the same terminal:

```bash
uv sync --locked

export POSTGRES_HOST=127.0.0.1
export POSTGRES_PORT=55433
export POSTGRES_USER=cf_mgmt_dev
export POSTGRES_PASSWORD=cf_mgmt_dev
export POSTGRES_DB=cfn_mgmt_dev
export CF_MGMT_DB_CONTAINER="cf-mgmt-dev-$(date +%s)"

docker run -d --name "$CF_MGMT_DB_CONTAINER" \
  -p "127.0.0.1:$POSTGRES_PORT:5432" \
  -e POSTGRES_USER -e POSTGRES_PASSWORD -e POSTGRES_DB postgres:17-alpine
for attempt in $(seq 1 30); do
  if docker exec "$CF_MGMT_DB_CONTAINER" pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"; then
    break
  fi
  sleep 1
done
docker exec "$CF_MGMT_DB_CONTAINER" pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"

PYTHON_DOTENV_DISABLED=1 ALEMBIC_DB_URL= uv run --locked alembic upgrade head
PYTHON_DOTENV_DISABLED=1 ALEMBIC_DB_URL= uv run --locked alembic current
PYTHON_DOTENV_DISABLED=1 ALEMBIC_DB_URL= uv run --locked uvicorn server.main:app \
  --app-dir src --host 127.0.0.1 --port 9000
```

Proceed only when the readiness check succeeds. The database credentials above
are for this disposable loopback-only development instance. Choose another free
`POSTGRES_PORT` before starting it if `55433` is already occupied.
If port `9000` is occupied, choose another uvicorn `--port` and use that port
in the health and API-documentation URLs below.

In another terminal, `curl --fail http://127.0.0.1:9000/health` should return
`{"status":"healthy"}`. Interactive API documentation is at
`http://127.0.0.1:9000/api/docs`. Stop the server with Ctrl+C, then run tests from
the original terminal, keeping its connection variables:

```bash
docker exec "$CF_MGMT_DB_CONTAINER" pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"
PYTHON_DOTENV_DISABLED=1 ALEMBIC_DB_URL= uv run --locked python - <<'PY'
import os
import psycopg2

connection = psycopg2.connect(
    dbname="postgres", host=os.environ["POSTGRES_HOST"],
    port=int(os.environ["POSTGRES_PORT"]), user=os.environ["POSTGRES_USER"],
    password=os.environ["POSTGRES_PASSWORD"], connect_timeout=5,
)
connection.close()
PY
POSTGRES_DB=ioc_test PYTHON_DOTENV_DISABLED=1 ALEMBIC_DB_URL= uv run --locked pytest tests/ -v
uv run --locked python scripts/generate_openapi_spec.py --check
```

The fixture creates and recreates tables in a separate **`ioc_test`** database.
Use only the dedicated PostgreSQL instance above for this command. It must not
target a database containing development or production data.

When finished, remove only the container created by this setup and its volumes:

```bash
docker rm -fv "$CF_MGMT_DB_CONTAINER"
```

### Full Stack Deployment

For full stack deployment (all services), see [deploy/](../deploy/README.md).

### Local Development

From the repository root, install Management's dependencies and start it through
the local tasks:

```bash
(cd cf-mgmt && uv sync --locked)
task infra:up
task run:cfn-mgmt
```

Infrastructure prepares the local database. The Management task loads root `.env`,
applies pending migrations and starts the source server. See the
[local workflow](../dev/README.md) for prerequisites and service startup order.

[Interactive Management API documentation](http://localhost:9000/api/docs)

After applying migration `0007`, restart the intended CE if multiple enabled registrations share
an endpoint. See [CFN's CE lifecycle contract](../api/ce/docs/CE-LIFECYCLE.md#endpoint-ownership)
for ownership, reconnect, and version compatibility details.

Migration `agent_identity_0008` changes the agent storage key. Stop older Management writers for
the target database before applying it; this is an application/key
cutover, not a mixed-version rolling upgrade. Existing runtime agent IDs remain
unchanged, and Management reads add a read-only `cf_agent_id` UUID. See the
[agent identity migration and manual checks](docs/DATABASE_MIGRATIONS.md#agent-storage-identity-agent_identity_0008).

Management startup applies pending Alembic migrations automatically. CF-owned
instants are stored as `timestamptz`; APIs return UTC RFC 3339 `Z` timestamps. See
the [timestamp contract](../docs/specs/utc-timestamps.md) for storage, output and
CE timestamp ownership.

### Encryption Keys

Memory provider credentials are encrypted using a Fernet key. The key is automatically generated on first run and stored in `.secrets/encryption.key` (gitignored). Each developer gets a unique key.

## Development

From the repository root, run the CF test suites with the shared database
configuration and Management test-database checks:

```bash
task test
```

Run formatting and image-build commands from `cf-mgmt/`:

```bash
task lint             # Fix linting issues
task docker-build     # Build Docker image
```

### Dependency maintenance

Normal setup uses `uv sync --locked` and commands use `uv run --locked` so a
metadata/lock mismatch fails instead of silently resolving new versions.
`task lock-check` checks consistency. To intentionally change dependencies,
edit `pyproject.toml`, run `uv lock` (or `uv lock --upgrade-package <name>` for a
selected upgrade), review `uv.lock`, then run `uv sync --locked` and the checks
above. Keep registry sources on public PyPI (`https://pypi.org/simple`).

uv manages Python environments, dependencies and package builds. The `uv_build`
backend packages both `server` and `app_logging` from `src/`.

## API Endpoints

[Interactive Management API documentation](http://localhost:9000/api/docs)

**IAM (Identity and Access Management):**

- API Keys: `GET|POST|DELETE /api/iam/api-keys`
- Users: `GET /api/iam/users`
- Roles: `GET /api/iam/roles`

**Workspaces:**

- Workspaces: `GET|POST|PUT|DELETE /api/workspaces`
- Workspace Members: `GET|POST|DELETE /api/workspaces/{workspace_id}/members`
- Workspace Invitations: `GET|POST|DELETE /api/workspaces/{workspace_id}/invitations`

**Workspace Resources:**

- Multi-Agentic Systems: `GET|POST|DELETE /api/workspaces/{workspace_id}/multi-agentic-systems`
- Cognitive Fabric Nodes: `GET|POST|PUT|DELETE /api/workspaces/{workspace_id}/cognitive-fabric-node`

MCP server names must be unique within a MAS; tool names must be unique within
their MCP server. Empty names are allowed individually and follow the same
uniqueness rule. Create and update reject duplicates with HTTP 422, including
direct API calls. The same native tool name may occur on different servers.

**CFN Audit Events** (from `cfn_cp` database):
- List all events: `GET /api/audit-events`
- Filter events: `GET /api/audit-events?resource_type=COGNITION_ENGINE&audit_type=CE_INVOKED`
- Filter shared outcomes and operational status: `GET /api/audit-events?outcome=BLOCK&success=true`
- Filter Proxy records: `GET /api/audit-events?audit_type=PROXY_MEDIATED`
- Legacy `decision=allow|block|modify` aliases also filter canonical outcomes across producers.

The optional top-level `outcome` supplements the preserved source details in
`audit_information`. See the [CF-owned audit contract](../api/enforcement/docs/proxy-audit-ingestion.md)
for outcome mappings, delivery requirements and rollout.
- Get event by ID: `GET /api/audit-events/{id}`

```bash
# List all CFN audit events
curl http://localhost:9000/api/audit-events/

# Filter by resource_type and audit_type
curl "http://localhost:9000/api/audit-events/?resource_type=COGNITION_ENGINE&audit_type=CE_INVOKED"

# Successful policy blocks; optional filters run in CFN before pagination
curl "http://localhost:9000/api/audit-events/?decision=block&success=true"

# Get a specific audit event by UUID
curl http://localhost:9000/api/audit-events/5bda66e6-1608-4f83-b7e4-aadbddce312c
```

**Other:**

- Audit Logs: `GET /api/audits`

## License

This project is licensed under the Apache License, Version 2.0 - see the [LICENSE.md](../LICENSE.md) file for full details.

Copyright (c) 2026 Cisco Systems, Inc. and its affiliates. All rights reserved.

Licensed under the Apache License, Version 2.0 (the "License"); you may not use this file except in compliance with the License. You may obtain a copy of the License at:

http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the specific language governing permissions and limitations under the License.

## Third-Party Notices

This project uses third-party open source components. See [THIRD-PARTY-NOTICES](../THIRD-PARTY-NOTICES) for copyright and license information.

## MAS onboarding metadata

See [MAS metadata](../api/mgmt/docs/MAS_METADATA.md) for the optional Stage 3 contract,
snapshot semantics, atomic reference validation and additive migration.

To connect an onboarded MAS to its telemetry, either configure the tracing
SDK's `application_id` with the UUID returned by onboarding and leave the MAS's
optional `application_id` unset, or retain an existing tracing application ID
and save it as `application_id` on MAS creation/update. CFN passes the configured
value to the CE, using the MAS UUID when unset or blank. Saving the field does
not reconfigure the application's tracing SDK.

Management API documentation is generated locally into
[the canonical schema](../api/mgmt/openapi/openapi.json). Run
`uv run --locked python scripts/generate_openapi_spec.py`, adding `--check`
for a nonmutating comparison, from this folder. A running Management server serves interactive documentation at
`/api/docs` and `/redoc`.
