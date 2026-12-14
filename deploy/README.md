# Deploy the Cognition Fabric stack

Deployment configurations for the IOC Scale - Cognition Fabric (CF) stack.

For policy support, upgrade Management (including `policy_management_0012`)
before CFN and the UI. Follow the [compatibility and CE adoption requirements](../api/ce/docs/policy-selection.md#limits-audit-and-upgrades)
and the [policy REST setup and verification](../api/mgmt/docs/POLICIES.md).

## Quick Start

Run these commands from the monorepo root in a Bash-capable environment. Install
Git, [Go Task v3](https://taskfile.dev/docs/installation), Docker with Compose
2.24.4+ and a running daemon, and Python 3 for preflight and readiness checks.
The HTTP examples use curl; generating `NEXTAUTH_SECRET` uses OpenSSL. To run
the NOA sample as well, follow its additional
[Python, uv and Proxy prerequisites](../docs/site/getting-started/quickstart.md#prerequisites).
Kubernetes install of the database, Management, CFN, UI, and optional Template
CE uses Helm 3.18.4 and kubectl; see [`helm/`](helm/README.md). SCOPE is a
separate Helm chart
([ioc-project/scope](https://github.com/ioc-project/scope/tree/main/deploy/k8s/charts/scope)).

1. Copy the root environment template:
   ```bash
   cp .env.example .env
   ```

   In root `.env`, set `ADMIN_USER_PASSWORD` to the password Management should
   use when it first creates the `admin` account. Set `NEXTAUTH_SECRET` to the
   output of:

   ```bash
   openssl rand -base64 32
   ```

   On Intel/AMD hosts, set `SCOPE_INFRA_PLATFORM=linux/amd64`. When enabling
   a Proxy, also set `ENFORCEMENT_PLATFORM=linux/amd64`. See
   [Architecture](#architecture) for the other per-service platform settings.

2. Start the stack with the published Template CE:
   ```bash
   task deploy:up
   ```

3. Stop the stack and preserve its volumes:
   ```bash
   task deploy:down
   ```

Set `DEPLOY_CE` in root `.env` or override it for a single Task run.

| Value | CE started by `task deploy:up` |
|---|---|
| `template` (default) | Published [Python Template CE](#template-ce) |
| `demo` | Published [Go Demo CE](#demo-ce) |
| `none` | Platform only, ready for [your own CE](#run-your-own-ce) |

By default, `task deploy:up` pulls the configured images before starting the
stack. To skip the explicit pull, set `DEPLOY_PULL=false` in root `.env` or run
`DEPLOY_PULL=false task deploy:up` for one run. Compose still applies its usual
pull policy during startup.

Set `DEPLOY_ENFORCEMENT=envoy` in root `.env` to start the Envoy overlay with
`task deploy:up`. Complete the [Envoy setup](enforcement/envoy/README.md) first.
Leave the value empty for the base stack.
Override the setting for one run with `DEPLOY_ENFORCEMENT= task deploy:up`.
`DEPLOY_*` selectors must be set in root `.env` or as shell environment
variables, including the one-run prefix form shown above.
To change the CE or enforcement flavor, run `task deploy:down` before bringing
the deployment back up with the new selection.

SCOPE normalization needs no LLM credentials. On-demand API metrics may require them.

### Kubernetes (Helm)

Helm charts live in [`helm/`](helm/README.md). `task cluster:up` creates a kind
cluster with the host-native `kindest/node` image (it ignores Compose
`DOCKER_DEFAULT_PLATFORM`); `task cluster:down` deletes it. Skip `cluster:up` if you already use
Docker Desktop Kubernetes or another cluster. `task helm:up` installs
`ioc-scale-db`, `cf-mgmt`, `cfn`, and `cf-ui` as one Helm release (it first
downloads the `ioc-scale-db` chart from `ghcr.io`, so it needs network access). Optional
`task helm:template-ce:up` installs the sample Template CE as a separate
release. SCOPE is a separate Helm chart
([ioc-project/scope](https://github.com/ioc-project/scope/tree/main/deploy/k8s/charts/scope)),
not this chart. Compose remains the path
for the Demo CE and Enforcement. Helm Postgres also hosts `cognition_store`
for an in-cluster SCOPE API.

If Compose Management, UI, or CFN is using host ports 9000, 9001, or 9002
(Compose CFN also holds 9003), stop those containers before port-forwarding
(no-op if they are not running):

```bash
docker stop ioc-scale-cf-mgmt-svc ioc-scale-cf-mgmt-plane-ui ioc-scale-cfn-svc \
  2>/dev/null || true
task helm:pf
```

Then open http://localhost:9001. The UI pod uses `http://cf-mgmt:9000`;
Management uses `http://cfn:9002`. Host NOA also needs
`kubectl port-forward svc/cfn 9003:9003` and, with in-cluster SCOPE,
`kubectl -n scope port-forward svc/scope-otel-collector 4318:4318`.
UI-only (Compose Management) is `task helm:ui:up` with
`HELM_MGMT_INTERNAL_URL`. On kind that must be an IPv4 host IP
(`getent ahostsv4`); `host.docker.internal` is not in pod DNS.
Leftover Compose CFN uses `HELM_CFN_URL` the same way.

### Deployment commands

All `deploy:*` commands call [`scripts/run-stack.sh`](scripts/run-stack.sh)
directly and load root `.env`. Exported shell settings override that file.

```bash
task deploy:doctor                         # check settings and required files
task deploy:config                         # render the selected Compose configuration
task deploy:pull                           # explicitly pull selected images
task deploy:up                             # pull, start detached, and wait for readiness
task deploy:status                         # list containers, including init jobs
task deploy:logs SERVICE=ioc-analytics-api  # follow one service; omit SERVICE for all
task deploy:down                           # stop the stack, preserving volumes
```

`up` waits up to 180 seconds by default (`STACK_WAIT_TIMEOUT`) and names pending
services on timeout. `down`, `status` and `logs` cover both CE profiles and the
Envoy overlay.

Stop development `run:*`/`run:*:image` tasks and use `task infra:down` before
switching to the published deployment. Startup refuses development-owned CF
containers or source processes occupying the selected CF ports. It allows
updates of its own containers. Stop the deployment with `task deploy:down`
before using the development workflow. The workflows share infrastructure but
keep separate CF databases: deployment uses `cfn_mgmt`/`cfn_audit`, development
uses `cfn_mgmt_local`/`cfn_audit_local` (with its management DB override).

### Direct script for advanced configuration

To select a custom environment file, invoke the script from the repository root
without Task's dotenv loading. `deploy:*` rejects a non-default `STACK_ENV` to
avoid mixing that file with root `.env`.

```bash
STACK_ENV=/absolute/path/to/stack.env STACK_ENFORCEMENT=envoy \
  bash deploy/scripts/run-stack.sh doctor
STACK_ENV=/absolute/path/to/stack.env STACK_ENFORCEMENT=envoy \
  bash deploy/scripts/run-stack.sh up
bash deploy/scripts/run-stack.sh --help
```

The direct script defaults to Go Demo CE; prepare its [policy](#demo-ce) first.
Set `STACK_CE=template|demo|none` to select a CE, `STACK_ENFORCEMENT=envoy`
for the optional overlay, and `STACK_SERVICE=<name>` for filtered `logs`. It does
not load `DEPLOY_*` selectors or automatically pull before `up`; use the script's
`pull` action explicitly. It uses the same readiness and ownership checks.

Shell values override the selected environment file. Set `COMPOSE_PROJECT_NAME`
in the shell for direct-script use and use the same settings for each action.
The default is `ioc-scale-cf-deployment`, preserving its network and volume
identities from any checkout. Stop with the script's `down` action when using
custom settings; it preserves volumes.

### Direct Compose

To start the base stack with Demo CE using Compose directly from the monorepo
root, load the same environment:

```bash
docker compose --env-file .env -f deploy/docker-compose.yml up -d
```

### Images

The stack uses published images. CF, SCOPE, and Proxy images come from GHCR.
Envoy and Nginx use their published Docker Hub images.

Service registry/tag selectors can be overridden in root `.env` without editing
Compose. Proxy components also accept full `image@sha256:...` references:

- CF and database services (`ioc-scale-db`, `ioc-scale-cf-mgmt-svc`,
  `ioc-scale-cf-mgmt-plane-ui`, `ioc-scale-cfn-svc`, `ioc-scale-cf-demo-ce`, and
  `ioc-scale-cf-deploy-template-ce`) use `CF_REGISTRY` with `IOC_SCALE_DB_TAG`,
  `CF_MGMT_SVC_TAG`, `CF_UI_TAG`, `CFN_SVC_TAG`, `CF_DEMO_CE_TAG`, and
  `CF_TEMPLATE_CE_TAG`. The registry defaults to `ghcr.io/ioc-project`.
  The database stays pinned to `0.2.0`, and CF application tags default to `latest`.
- Enforcement Proxy services use `PROXY_REGISTRY`, which defaults to
  `ghcr.io/ioc-project`. The packages are `ioc-sidecar` and `ioc-wasm`, with tags defaulting to `latest`.
  See [Proxy image overrides](enforcement/README.md#proxy-images).
- SCOPE images: `SCOPE_REGISTRY` defaults to `ghcr.io/ioc-project/container-images`.
  `norm` uses `scope-norm-worker` with `SCOPE_IMG_TAG`.
  `ioc-analytics-api` uses `scope-cognition-fabric-ioc-analytics-api` with
  `SCOPE_API_IMG_TAG`; `event-exporter` uses `scope-cognition-fabric-event-exporter`
  with `SCOPE_EVENT_EXPORTER_IMG_TAG`. All tags default to `latest`.
  Set `SCOPE_API_IMAGE` only to override the full API image reference.

Settings in root `.env` override these defaults.

The database image source is in this directory. See
[`docker-db/`](docker-db/) for the Dockerfile and how to publish a new tag.

### Template CE

The published [Template CE](../samples/template-ce/README.md) starts by default
with `task deploy:up` and uses `TEMPLATE_CE_DECISION` for its sample verdict.
The deployment waits for its health listener on port `8082`. In Management,
verify that the CE is online, then associate it with the MAS it should evaluate.

### Demo CE

`ioc-scale-cf-demo-ce` is the Go [Demo CE](../samples/demo-ce/README.md).
It registers with CFN and evaluates identity and content rules per MAS from a
JSON config file. The direct script and base Compose default to Demo CE.
To select it through Task, use `DEPLOY_CE=demo task deploy:up` after preparing
the policy file below.

The CE waits for CFN to become healthy, then registers with `enforcing_url`
and `enforcing_endpoint` for gRPC, plus `health_url` and `health_endpoint`
(`/healthz`) for HTTP health probes. An existing registration is updated by
PATCH after a conflict. The CE sends no heartbeats after registration; CFN
probes its health endpoint. `/readyz` returns 200 after registration succeeds.

The config file is [`demo-ce/config/config.json`](demo-ce/config/config.json), a generic
starter mounted read-only at `/etc/demo-ce/config.json` through `CE_CONFIG_FILE`.
Before use, replace `replace-with-your-mas-id` with the id of your MAS and the
example identities (`my-agent`, `my-tool`, `my-llm`) with those your MAS submits.
A MAS that is not listed in the file is denied. To use your own file, set
`DEMO_CE_CONFIG_FILE` in `.env`; relative paths resolve from `deploy/`.
The launcher checks that the file exists before starting Demo CE.

Other settings: `CF_DEMO_CE_TAG` (image tag), `DEMO_CE_NAME` (name in CFN),
`DEMO_CE_LOG_FORMAT` (`console` or `json`), `LOG_LEVEL`, and `NO_COLOR`.
`CE_CONTEXT_WAIT`, `CE_CONTEXT_ATTEMPTS`, and `CE_CONTEXT_RETRY_WAIT` control
context retries. Evidence is selected per content rule in the JSON file.
The CE uses `SCOPE_API_URL=http://ioc-analytics-api:8000` for runtime context
and Cognition Store access.
Pre-call events can also be published to `http://ioc-scale-cf-demo-ce:18000/events`
from the Compose network (or `http://localhost:18000/events` from the host).
See the [Demo CE configuration reference](../samples/demo-ce/CONFIGURATION.md)
for the file format.

### Run your own CE

```bash
DEPLOY_CE=none task deploy:up
```

Start your CE separately after CFN is healthy. The `task run:*-ce` launchers
belong to the local CF workflow. For a Template-derived host process on Docker
Desktop, run the following from `samples/template-ce/` with available ports:

```bash
CFN_URL=http://127.0.0.1:9002 \
  COGNITION_ENGINE_HOST=host.docker.internal \
  COGNITION_STORE_URL=http://127.0.0.1:8081 \
  GRPC_PORT=50051 HEALTH_PORT=8082 HTTP_PORT=8080 \
  uv run --frozen python -m src
```

CFN needs to reach the CE's advertised gRPC and HTTP listeners. On Linux Docker
Engine, use a reachable host address and bind the listeners there, or run the CE
in a container on the deployment network.

For a container, join `<COMPOSE_PROJECT_NAME>_default` as an external network.
The default is `ioc-scale-cf-deployment_default`. Use
`http://ioc-scale-cfn-svc:9002` for registration and
`http://ioc-analytics-api:8000` for SCOPE evidence. Advertise the CE's own
network name and ports. Stop or disconnect the custom container before
`task deploy:down` to let Compose remove the network. Recreate or reconnect it
after the next startup.

Verify the CE is online in Management and associate it with the intended MAS.

### Enforcement (optional)

Follow the [Envoy setup guide](enforcement/README.md), then run
`DEPLOY_ENFORCEMENT=envoy task deploy:up`. The
[direct script](#direct-script-for-advanced-configuration) accepts
`STACK_ENFORCEMENT=envoy`. Envoy calls CFN for decisions and audits. Its example
starts unprovisioned and rejects protected traffic. Attaching/activating a MAS is a
developer workflow. For native NOA A2A, follow the
[onboarding and Task setup](../dev/README.md#noa-onboarding-and-proxy-mode).

## Services

| Service | Port | Description |
|---------|------|-------------|
| `ioc-scale-db` | 5456 | AgensGraph + pgvector + TimescaleDB database. Built from [`docker-db/`](docker-db/) in this repo. Hosts `cfn_mgmt`, `cognition_store` and `cfn_audit` |
| `ioc-scale-cf-mgmt-svc` | 9000 | Management backend API |
| `ioc-scale-cf-mgmt-plane-ui` | 9001 | Management plane UI (Next.js) |
| `ioc-scale-cfn-svc` | 9002 (HTTP), 9003 (gRPC) | Cognition Fabric Node |
| `ioc-scale-cf-deploy-template-ce` | 50051 (gRPC), 8082 (health), 8080 (notifications), loopback only | Python Template CE, default for Task |
| `ioc-scale-cf-demo-ce` | 18001 (gRPC), 18000 (HTTP), loopback only | Go Demo CE with JSON configuration, default for the direct script and base Compose. See [Demo CE](#demo-ce) |

### SCOPE infrastructure

| Service | Port | Description |
|---------|------|-------------|
| `rabbitmq` | 5672 (AMQP), 15672 (management UI) | Message broker for the worker pipeline |
| `neo4j` | 7474 (HTTP), 7687 (Bolt) | Knowledge graph store |
| `clickhouse-server` | 8123 (HTTP), 9009 (native TCP) | Raw telemetry store the workers read sessions from |
| `otel-collector` | 4317 (OTLP gRPC), 4318 (OTLP HTTP) | Writes telemetry to ClickHouse and forwards logs to `event-exporter` |
| `ioc-analytics-api` | 8081 | SCOPE API with Cognition Fabric endpoints enabled and caching disabled |
| `event-exporter` | 4417 (OTLP gRPC) | Receives runtime-event logs and delivers configured callback notifications |

The deployment includes ClickHouse and the OTel Collector for telemetry storage
and ingestion. The SCOPE integration runs `norm` as a background worker and serves
enrichment and metrics on demand through the API. The API uses the bundled
`cognition_store` PostgreSQL database for findings.

Send all OTLP telemetry (traces, metrics, and logs) to `http://localhost:4318`
from the host or `http://otel-collector:4318` on the Compose network. The collector
writes telemetry to ClickHouse and automatically forwards OTLP logs to
`event-exporter`.

Apps that bypass the collector can send runtime-event logs directly over OTLP
gRPC to `localhost:4417` from the host or `event-exporter:4417` on the Compose
network. Do not send the same logs to both endpoints, as this can trigger
duplicate callbacks.

Notification rules in [`event-exporter-config.yaml`](event-exporter-config.yaml)
are opt-in (`rules: []`). Add filter expressions and reachable callback URLs,
or set `EVENT_EXPORTER_CONFIG_FILE` to a custom rules file.

ClickHouse publishes its native port on host `9009` rather than `9000`, which
already belongs to `ioc-scale-cf-mgmt-svc`. Inside the compose network it is
still reached on `9000`, which is what
[`otel-collector-config.yaml`](otel-collector-config.yaml) points at.

#### Connecting ClickHouse to the workers

The collector writes spans, but it does not know about the columns the workers
read or about RabbitMQ. Two one-shot services configure that connection on
startup. `scope-clickhouse-init` waits five seconds, adds the materialized trace
columns, and creates the RabbitMQ-backed view. `scope-rabbitmq-init` then binds
the `claris` exchange to the `new_session_in` queue declared by `norm`.

The operations are idempotent and run automatically with `docker compose up`.
The `claris` exchange and worker-internal `/claris` paths are still used by the
upstream SCOPE image and must not be renamed.
Set `SCOPE_INIT_DELAY_SECONDS` to change the initial grace period. See
[`scripts/README.md`](scripts/README.md) for verification and recovery commands.

### SCOPE worker

The normalization worker exposes no ports and receives sessions over RabbitMQ.

| Service | Description |
|---------|-------------|
| `norm` | Normalization; pipeline entry point |

### MAS sample app

For the [bundled NOA A2A MAS](../samples/noa-trip-planner-a2a/README.md), start
the base platform with `task deploy:up` and `DEPLOY_ENFORCEMENT` unset or empty.
Follow the [NOA onboarding guide](../dev/README.md#noa-onboarding-and-proxy-mode)
using the MAS and MCP server IDs from this deployment.

The NOA declaration records the coordinator/agent tracing application ID in CF.
`NOA_MAS_ID` still contains the CF UUID used by the Proxy. Other MASes can instead
use their assigned CF UUID as the tracing application ID; see the
[two identity options](../samples/noa-trip-planner-a2a/mas/README.md#match-the-mas-to-its-telemetry).

Keep CFN's HTTP and gRPC ports `9002` and `9003` and the collector port
`4318` reachable. `task run:full-mas` builds NOA from this checkout and
starts its own Envoy and controller in a separate Compose project. The
[standalone overlays](enforcement/README.md) are available for component testing.
Stop the foreground task or run `task noa:down` before stopping CF with
`task deploy:down`, or the script's `down` action when using custom settings.

#### NOA Demo CE policy

This setup applies when you select Demo CE with `DEPLOY_CE=demo task deploy:up`
or use the direct script with its Demo CE default.

Copy [the NOA Demo CE policy](../dev/noa-demo-ce.example.json) into `.local/`
and replace the MAS and MCP server ID placeholders. Include the existing
policies for any other MASes served by this Demo CE. Set `DEMO_CE_CONFIG_FILE`
in root `.env` to the policy path relative to `deploy/`, for example
`../.local/noa-demo-ce.json`. Run `DEPLOY_CE=demo task deploy:up` (or the direct
script with the same settings) to apply a new mount path. If you edit the policy at the
existing path, stop and start the deployment with the same workflow so the CE
reloads the file. Wait for the associated CE to show as online in Management.

#### Verify the NOA sample

Send a request once `task run:full-mas` reports NOA ready.

```bash
curl -X POST http://localhost:8125/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"Plan a 1-day trip to Celestia"}'
```

The session only reaches Neo4j after the app emits its `session.end` span,
which the SDK sends on a five-minute idle timeout or at exit.

## Configuration

See the root [`.env.example`](../.env.example) for all available configuration options. Key settings:

- `IOC_SCALE_DB_*` - Database credentials
- `ADMIN_USER_PASSWORD` - Admin password for mgmt backend
- `CF_ENFORCEMENT_ADDRESS`, `CF_ENFORCEMENT_TIMEOUT`, `CF_ENFORCEMENT_ALLOW_PLAINTEXT` -
  CFN gRPC connection settings passed to the enforcement adapters.
  Defaults are `ioc-scale-cfn-svc:9003`, `2s` and `true` for the local stack.
- `CF_REGISTRY`, `*_TAG` - Source and version of the CF service images (see above)
- `PROXY_REGISTRY`, `ENFORCEMENT_*_TAG`, `ENFORCEMENT_*_IMAGE` - Registry, tag and
  full-image settings for the Proxy images. Full image references take precedence.
- `SCOPE_REGISTRY`, `SCOPE_IMG_TAG`, `SCOPE_API_IMG_TAG`,
  `SCOPE_EVENT_EXPORTER_IMG_TAG` - Source and version of the SCOPE images
- `SCOPE_API_IMAGE` - Optional full API image reference
- `SCOPE_ENABLE_COGNITION_FABRIC_ENDPOINTS` - Defaults to `true`
- `EVENT_EXPORTER_CONFIG_FILE` - Notification rules file, relative to `deploy/`
- `OPENAI_API_KEY` - Optional LLM credentials for on-demand API metrics
- `CLICKHOUSE_*` - Read by the workers and the OTel collector. `CLICKHOUSE_HOST`
  defaults to the bundled `clickhouse-server`; set it to `host.docker.internal`
  to use an external instance instead.
- `NEO4J_PASSWORD` - Shared by `neo4j`, `ioc-analytics-api` and `norm`; defaults to
  `testpassword` when unset. `NEO4J_USERNAME` (default `neo4j`) is shared the same way.
- `SCOPE_POSTGRES_DB` - Cognition Store database, defaults to `cognition_store`
- `SCOPE_INIT_DELAY_SECONDS` - Grace period before automatic ClickHouse/RabbitMQ
  bridge initialization starts. Defaults to 5 seconds.

### Architecture

Platform is set per service through the environment, because the images differ:

- `SCOPE_WORKER_PLATFORM` (default `linux/amd64`) - API and normalization worker.
- `SCOPE_INFRA_PLATFORM` (default `linux/arm64`) - RabbitMQ, Neo4j, ClickHouse
  and the OTel collector. These must
  match the host architecture; RabbitMQ's Erlang runtime crashes during
  feature-flag setup when emulated. Set to `linux/amd64` on an Intel/AMD host.

## Access

Authenticate Docker if your configured GHCR packages require access:

```bash
echo "$GITHUB_TOKEN" | docker login ghcr.io -u "$GITHUB_USERNAME" --password-stdin
```
