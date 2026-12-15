<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# IoC testbed

A portable Compose environment consuming published images. This folder contains
its own configuration, initialization, tooling and documentation; it can be copied
into another repository or used on its own.

The installed subset includes CF Management, UI and CFN; SCOPE's integration API
and Cognition Store, normalization worker and event exporter; Template and Demo
CE overlays; Postgres/AgensGraph/pgvector, RabbitMQ, Neo4j, ClickHouse and OTel.
Template is the default CE. This subset does not include proxy/MAS onboarding or
a complete instrumented MAS example.

## Setup

Install these tools and make them available on PATH:

| Tool | Minimum | Installation |
| --- | --- | --- |
| Docker Engine or Docker Desktop | Engine 20.10, running Linux containers | [Engine](https://docs.docker.com/engine/install/), [Desktop](https://docs.docker.com/desktop/setup/install/mac-install/) |
| Docker Compose plugin | 2.24.4 | [Compose](https://docs.docker.com/compose/install/) |
| Task | 3.53.1 | [Task](https://taskfile.dev/installation/) |
| uv | 0.8.15 | [uv](https://docs.astral.sh/uv/getting-started/installation/) |
| OpenSSL | For generating local secrets | [OpenSSL](https://openssl-library.org/source/) |
| Git | Only for cloning | [Git](https://git-scm.com/downloads) |

On macOS use Docker Desktop. On Windows run the commands inside WSL2 with Docker
Desktop's WSL integration and the other tools installed inside WSL. On Linux use
Engine and the Compose plugin, with access to the Docker socket. Task uses uv
to select Python 3.11, downloading it on first use if needed. No manual Python
installation, Python packages, virtual environment or source builds are required.
The uv commands disable project and configuration discovery and dotenv loading;
Task loads this folder's `.env` with the precedence described below.
An active compatible Python 3.11 environment may supply the interpreter; uv does
not install packages into it.

The SCOPE API and normalization units use `linux/amd64` here; ARM machines need
Docker's amd64 emulation support. RabbitMQ always uses the daemon's native
architecture because its Erlang runtime is unreliable under emulation. Other
images use the daemon's architecture unless `IOC_TESTBED__PLATFORM=linux/amd64` or
`linux/arm64` is set. Fixed SCOPE platforms take precedence over this preference.
Published tags must support your architecture; versions are listed in
[versions.yaml](versions.yaml). Tags are version pins, not immutable digests.

From a fresh clone:

```sh
git clone https://github.com/ioc-project/cognition-fabric.git
cd cognition-fabric/testbed
cp .env.example .env
```

For a copied folder, enter that folder and perform the same copy step. Edit
`.env`, replacing all six `change-me` values. Generate each secret separately:

```sh
openssl rand -hex 32
```

The six secrets configure the shared IoC database, RabbitMQ, ClickHouse, Neo4j,
the CF admin password and UI authentication respectively. No LLM credentials
are consumed by the installed features. The file is never created automatically.
Every testbed setting uses the `IOC_TESTBED__` prefix, including selectors,
image overrides and color controls. These settings map to the native environment
names required by the published images. Unprefixed component variables do not
configure the testbed. `IOC_TESTBED__INTERNAL_*` names are reserved for tooling.
Keep private configurations under `private/`; `.env` variants, `private/` and
`.local/` are ignored. Exported variables override `.env`; Task command-line
assignments override both. Explicit empty `IOC_TESTBED__CES=` means no CE.

The database login and endpoints are explicit in `.env.example`:
`IOC_TESTBED__SCALE_DB_USER=testbed`, `IOC_TESTBED__SCALE_DB_HOST=ioc-testbed-db`, `IOC_TESTBED__SCALE_DB_INTERNAL_PORT=5432`,
`IOC_TESTBED__SCALE_DB_PORT=5456` and `IOC_TESTBED__CFN_AUDIT_DB_NAME=cfn_audit`. Its password is the
`IOC_TESTBED__SCALE_DB_PASSWORD` value you set in this folder's `.env`. For a reused
database volume, use its existing credentials.

If Management requires bearer authentication, also set `IOC_TESTBED__CF_MGMT_API_TOKEN` in
this folder's `.env` to a token supplied by that Management installation. The
testbed consumes this credential only for its HTTP checks. Token issuance is
not specified by the documented Management API and is not automated here;
the six service secrets alone do not provide an API token. Without a token,
checks succeed only where the API permits anonymous access. Otherwise they
report `Unavailable` until a valid token is configured.

```sh
task check:offline
task up
task check
task health
uv run --no-project --no-config --no-env-file --python 3.11 python scripts/cf-verify-registration.py
```

`up` starts infrastructure, ensures the application databases, starts the selected
services and runs applicable SCOPE initialization. After Compose starts the
dependency graph, a final role-aware readiness poll has a 240-second limit;
initialization waits are separately bounded. Image downloads and dependency
startup add to that time. If startup fails, use `task status` and `task logs IOC_TESTBED__UNIT=scope.api` (or the failed unit),
resolve the cause and rerun `task up`. No unrelated project is stopped to free ports.
The host-port preflight permits recently closed TCP connections so `task down`
followed by `task up` can reuse the same ports. An active listener outside this
project still causes a port-conflict error.

Open <http://localhost:9001> and log in as `admin` with `IOC_TESTBED__CF_MGMT_ADMIN_USER_PASSWORD`.
The verification script requires Management's API to report the configured CFN's
Default Workspace association and an enabled, online Template CE. The public
offline checks were exercised with uv 0.8.15, Python 3.11.13, Task 3.53.1 and Compose
2.39.2; live readiness must be checked on the configured Docker installation.

## Commands and selection

Run commands from this folder:

| Command | Behavior |
| --- | --- |
| `task up` | Reconcile the selected project services and wait for managed readiness |
| `task init` | Repeat applicable database and telemetry/queue jobs against configured endpoints |
| `task health` | Check selected managed daemons/jobs and the external-CFN probe when applicable |
| `task status` | Group selected managed readiness by unit ID, with CF registration and browser URLs |
| `task logs IOC_TESTBED__UNIT=cf.cfn` | Last 100 log lines for that unit; omit IOC_TESTBED__UNIT for all project containers |
| `task pull` | Pull selected published images |
| `task delete` | Show project containers/volumes and permanently remove them after typing `delete` |
| `task config` | Print the selected Compose JSON; **includes secrets** when configured |
| `task check` | Public-file checks followed by current configuration and live credential checks |
| `task check:offline` | Public-fixture scans, renders, selection/readiness and relocation checks |
| `task down` | Remove project containers, retaining volumes and the shared network |

`task check` runs the offline checks, then loads this folder's effective settings
and checks the selected running services. It returns nonzero for invalid settings,
unready services, rejected credentials or configuration drift. It requires `.env`
and Docker; run it after `task up`. Each result ends with a green `✓` or red `✗`
in a terminal. Runtime diagnostics report all results so multiple mismatches are visible.
`task check:offline` uses only public fixtures, leaving your real `.env` unread,
and temporary loopback sockets to check port reuse and active conflicts. It stops
at the first fixture failure. Once uv has provisioned Python, this command needs
no network access. Redirected output has no color
by default; `IOC_TESTBED__NO_COLOR=1 task check` disables color, and
`IOC_TESTBED__FORCE_COLOR=1 task check` enables it when redirecting output. `IOC_TESTBED__NO_COLOR` takes
precedence when both are set.

## Credentials and starting fresh

`.env` supplies initial credentials and the credentials used by clients. Persistent
accounts can retain their password after containers are removed: `task down`
keeps their data volumes. Editing `.env` alone does not rotate those accounts.
For an existing admin account, `IOC_TESTBED__CF_MGMT_ADMIN_USER_PASSWORD` must match its current
password. Use `task delete` when you intend to discard the stored accounts and data.

| Setting | Runtime validation |
| --- | --- |
| `IOC_TESTBED__SCALE_DB_PASSWORD` | Authenticated PostgreSQL TCP `SELECT 1` for the bootstrap and application databases |
| `IOC_TESTBED__SCOPE_RABBITMQ_PASSWORD` | Authenticated management API `GET /api/whoami` |
| `IOC_TESTBED__SCOPE_CLICKHOUSE_PASSWORD` | Authenticated HTTP `SELECT 1` |
| `IOC_TESTBED__SCOPE_NEO4J_PASSWORD` | Authenticated transactional HTTP `RETURN 1` |
| `IOC_TESTBED__CF_MGMT_ADMIN_USER_PASSWORD` | Admin login and session check through the selected UI's public NextAuth API |
| `IOC_TESTBED__CF_UI_NEXTAUTH_SECRET` | Matches the running UI configuration; it is a session signing/encryption secret |

Checks also compare selected clients' active connection/session secrets with their
running container environment. Old server bootstrap inputs are not treated as
the stored account password; account validity is established by authentication.
Admin login is checked when both managed Management and UI are selected. An
excluded UI leaves that login check outside the selected scope. No CF application
tables are read and no credentials are changed by checks.
The DB check requires its managed network endpoint (default `IOC_TESTBED__SCALE_DB_HOST=ioc-testbed-db`)
on container port `5432`; custom external DB endpoints need independent validation.

To discard the installation's stored data and initialize a fresh installation
from this folder's effective configuration:

```sh
task delete
```

This lists the containers and volumes belonging to the `ioc-testbed` project and
prompts `Type delete to confirm:`. Type exactly `delete` in an interactive terminal.
Any other answer, EOF or noninteractive input cancels without removing resources.
There is no confirmation bypass. After confirmation it removes those containers
and permanently deletes their project-owned volumes, including database contents,
queues and stored registrations. The shared network and external containers remain.
A volume still used by an external container is retained. `task delete` reports
the failure and lists the project volumes that remain.

Then start again using the desired selectors and verify the new credentials:

```sh
task up
task check
```

Repeat any `IOC_TESTBED__CES`/`IOC_TESTBED__EXCLUDE` selectors your installation needs; use `IOC_TESTBED__EXCLUDE=cf.cfn`
when providing an independent CFN.

`delete` works with a missing or invalid `.env` and does not render startup
configuration. It is different from `down`, which retains all persistent data.

The checks use the services' published interfaces:
[RabbitMQ HTTP API](https://www.rabbitmq.com/docs/http-api-reference),
[ClickHouse HTTP](https://clickhouse.com/docs/interfaces/http),
[Neo4j transactional HTTP](https://neo4j.com/docs/http-api/current/transactions/),
and [NextAuth REST](https://next-auth.js.org/getting-started/rest-api).

`task health` shows aligned `Container <actual-name>` rows with green `Healthy`,
`Running` (no Docker healthcheck) or `Exited (0)` (successful initialization job)
states. Unready containers are red; deferred jobs and unprobed external units
are yellow. Missing containers use `Service <service-name>` rows. `External <unit>`
rows identify unmanaged components. A green `Verified healthy` requires
the external-CFN network probe to succeed. The same `IOC_TESTBED__NO_COLOR`/`IOC_TESTBED__FORCE_COLOR`
controls apply. Red or yellow states make `task health` return a nonzero exit
code.
External HTTP probes are declared per unit under `external_probe` in
`components.yaml`: `origin`, `url_setting`, `default_url` and `path`. The selected,
running origin container must provide `curl` to reach the configured endpoint.

`task status` uses the same managed readiness checks and selectors as `task health`,
presented as YAML-style sections: `cf`, `scope`, `ces`, `infra` and
`initialization`. Keys such as `cf.ui` and `scope.api` match the catalogue IDs
used by `IOC_TESTBED__EXCLUDE`. Initialization jobs appear in their own section. Excluded
units show `Excluded`; jobs outside the selection because a prerequisite is
excluded show `Deferred`. These rows are informational and do not fail status.
A managed container still present for an excluded unit is a conflict: rerun
`task up` with the same selectors. `status` does not probe excluded components;
use `task health` explicitly to verify a configured external replacement.

Browser `url` and `api_url` fields use published ports; explicit `IOC_TESTBED__CF_UI_AUTH_URL`
and `IOC_TESTBED__CF_UI_BROWSER_API_URL` supply the CF UI and Management API browser addresses.
UI links are configured in
`components.yaml`, so additional SCOPE and CE interfaces can supply them when
available. Links omit embedded credentials, query strings and fragments.

The `cf.registration` section runs `cf-verify-registration.py` with the effective
settings. Registration checks use only Management's documented HTTP API:
`GET /api/cognition-fabric-nodes`,
`GET /api/cognitive-fabric-node/{id}/workspaces` and
`GET /api/cognition-engines?cfn_id=...`. They match `IOC_TESTBED__CFN_NAME`, Default Workspace
and `IOC_TESTBED__CE_TEMPLATE_NAME` against these HTTP responses. Demo-only or empty CE
selections report `Not applicable`. The check's subject, origin and required
participants are declared in `components.yaml` under `status_checks`.
If any required participant is outside the managed selection, registration shows `Not checked`
with the missing unit IDs and does not affect the status exit code. The
standalone verification script remains available for an external replacement.

Status displays `Registered`, `source: Management API`, the reported CE version/state,
enabled flag and `last_seen`. These are API-reported observations, not proof of
recent communication or an end-to-end data flow. No age threshold or automatic
probe retry is applied. Offline/disabled CE state remains visible and makes
status fail. Missing or ambiguous registration also fails; API access errors
are reported as `Unavailable`. Requests have five-second timeouts and the status
helper has a twenty-second limit. HTTP redirects are not followed.
If the API lists several versions with the configured CE name, the single enabled
version is selected. If there is no unique enabled version, checks report the
ambiguity. Use Management to disable or remove obsolete versions and leave one
intended version enabled. Image tags are not interpreted as CE registration versions.

The standalone script uses Management's configured published host port; override
it with `--api-url https://management.example.test` when needed. Status uses the
displayed Management API address. Use the same settings as startup; when running
the script directly, export settings supplied as Task command-line assignments.
`--cfn-id` checks the API-reported identity and `--since` requires its `last_seen`
to be later than a supplied timestamp. These checks use only the HTTP responses;
API authorization failures are reported as `Unavailable`.
Bearer tokens are sent only to the configured endpoint, with redirects disabled.
An endpoint receiving a token must use HTTPS unless it is on host loopback.
Loopback requests bypass environment proxy settings; other endpoints use the
normal environment proxy configuration.

Verification is read-only; failures are shown inline. `task status` exits nonzero
when selected managed readiness, a selection conflict or an applicable
registration check fails. Its output
uses the same color controls, and is parseable YAML when color is disabled.

```sh
task up IOC_TESTBED__CES=template,demo
task config IOC_TESTBED__CES=demo
task config IOC_TESTBED__CES=
task up IOC_TESTBED__EXCLUDE=cf.cfn
task config IOC_TESTBED__CES=template,demo IOC_TESTBED__EXCLUDE=scope.norm,ce.demo
task pull IOC_TESTBED__CFN_TAG=2026-12-14-5bc422a
```

`IOC_TESTBED__CES` accepts `template`, `demo`, a comma-separated combination or an explicit
empty value. `IOC_TESTBED__EXCLUDE` accepts comma-separated groups `cf`, `scope`, or units
`cf.mgmt`, `cf.cfn`, `cf.ui`, `scope.api`, `scope.norm`, `scope.event-exporter`,
`ce.template`, `ce.demo`. Shared infrastructure is always managed. Unknown IDs
fail before mutations. Excluded services are removed from the selected Compose
model and cannot be started through dependencies. Their endpoint configuration
and stored registrations remain available to replacements.

Exclusions supplied on the command line apply to that invocation: repeat them
on `up`, `init`, `health`, `status`, `pull`, `check` and `config`, or set them in `.env`.
SCOPE jobs whose prerequisites are excluded are deferred during `up`. Once the
replacement prerequisites are ready, `task init` explicitly retries those jobs
against configured endpoints; `health` reports incomplete jobs. Unprobed excluded
units appear as `External <unit>` rows with a yellow `Not probed` status; health
cannot claim complete readiness for them.

Template registers natively once at startup. If CFN was unavailable, restart
Template explicitly after CFN is ready. `health` checks container readiness, not
CE registration; use the verification script for registration evidence. Demo
needs a policy prepared for the intended MAS before live use: copy the included
[example](compose/ces/demo/config/config.json) under `private/`, edit its MAS and
participant IDs/rules, and set `IOC_TESTBED__CE_DEMO_CONFIG_FILE=./private/demo-policy.json`.

Each entry in `versions.yaml` names its repository, tag and two override variables.
An empty override uses the default. A full reference wins over its tag override.
Jobs reuse their parent's artifact entry. For example `IOC_TESTBED__CFN_IMAGE` replaces only
the CFN image; `IOC_TESTBED__SCOPE_API_TAG` replaces only the SCOPE API tag.

## Ports and connections

All published ports bind to `127.0.0.1`. Internal clients use container ports and
namespaced DNS on the external Docker bridge network `ioc-testbed`.
Compose uses project `ioc-testbed` and short service names such as `rabbitmq`,
producing container names such as `ioc-testbed-rabbitmq-1`. Explicit network
aliases such as `ioc-testbed-rabbitmq` provide the component endpoints. Short
service names also resolve on this shared network; attached clients should use
the namespaced aliases. Selectors use the stable unit IDs, for example
`IOC_TESTBED__EXCLUDE=cf.cfn`.

| Unit | Host → container ports | Host-port variable(s) |
| --- | --- | --- |
| `infra.db` | 5456 → 5432 | `IOC_TESTBED__SCALE_DB_PORT` |
| `cf.mgmt` | 9000 → 9000 | `IOC_TESTBED__CF_MGMT_PORT` |
| `cf.ui` | 9001 → 9001 | `IOC_TESTBED__CF_UI_PORT` |
| `cf.cfn` | 9002 HTTP, 9003 gRPC | `IOC_TESTBED__CFN_HTTP_PORT`, `IOC_TESTBED__CFN_GRPC_PORT` |
| `scope.api` | 8081 → 8000 | `IOC_TESTBED__SCOPE_API_PORT` |
| `scope.event-exporter` | 4417 gRPC | `IOC_TESTBED__SCOPE_EVENT_EXPORTER_GRPC_PORT` |
| `infra.rabbitmq` | 5672 AMQP, 15672 management | `IOC_TESTBED__SCOPE_RABBITMQ_AMQP_PORT`, `IOC_TESTBED__SCOPE_RABBITMQ_MANAGEMENT_PORT` |
| `infra.neo4j` | 7474 HTTP, 7687 Bolt | `IOC_TESTBED__SCOPE_NEO4J_HTTP_PORT`, `IOC_TESTBED__SCOPE_NEO4J_BOLT_PORT` |
| `infra.clickhouse` | 8123 HTTP, 9009 → 9000 native | `IOC_TESTBED__SCOPE_CLICKHOUSE_HTTP_PORT`, `IOC_TESTBED__SCOPE_CLICKHOUSE_NATIVE_PORT` |
| `infra.otel` | 4317 gRPC, 4318 HTTP | `IOC_TESTBED__OTEL_COLLECTOR_GRPC_PORT`, `IOC_TESTBED__OTEL_COLLECTOR_HTTP_PORT` |
| `ce.template` | 50051 gRPC, 8080 notifications, 8082 health | `IOC_TESTBED__CE_TEMPLATE_GRPC_PORT`, `IOC_TESTBED__CE_TEMPLATE_NOTIFICATION_PORT`, `IOC_TESTBED__CE_TEMPLATE_HEALTH_PORT` |
| `ce.demo` | 18001 gRPC, 18000 HTTP | `IOC_TESTBED__CE_DEMO_GRPC_PORT`, `IOC_TESTBED__CE_DEMO_HTTP_PORT` |

Changing a host publication does not change internal or advertised endpoints.
When moving the UI/API host ports, also set `IOC_TESTBED__CF_UI_BROWSER_API_URL` and `IOC_TESTBED__CF_UI_AUTH_URL`.
Public settings combine `IOC_TESTBED__` with the component's prefix. The port
variables above configure host publications; `IOC_TESTBED__SCALE_DB_INTERNAL_PORT`
and `IOC_TESTBED__SCOPE_*_INTERNAL_*_PORT`
settings configure client connections inside the Docker network. Compose maps
these public settings to each published image's container environment names.
The following settings can be added to `.env` or passed as Task assignments:

| Setting | Default / consumers |
| --- | --- |
| `IOC_TESTBED__CFN_NAME` | `testbed-cfn`, shared by Management and CFN; controls Default Workspace auto-assignment |
| `IOC_TESTBED__CFN_IP` | `Not Set`, CFN identity metadata; preserve it in a replacement |
| `IOC_TESTBED__CFN_URL` | `http://ioc-testbed-cfn:9002`, Management/CEs and external diagnostic probe |
| `IOC_TESTBED__CF_MGMT_URL` | `http://ioc-testbed-cf-mgmt:9000`, CFN registration/heartbeat |
| `IOC_TESTBED__CF_UI_INTERNAL_API_URL` | `http://ioc-testbed-cf-mgmt:9000`, UI server |
| `IOC_TESTBED__CF_UI_BROWSER_API_URL` | `http://localhost:9000`, browser |
| `IOC_TESTBED__CF_UI_AUTH_URL` | `http://localhost:9001`, authentication callback |
| `IOC_TESTBED__SCOPE_API_URL` | `http://ioc-testbed-scope-api:8000`, CEs and norm |
| `IOC_TESTBED__SCALE_DB_PASSWORD` | Required shared IoC database password; mapped to `POSTGRES_PASSWORD` in the database, CF and SCOPE containers |
| `IOC_TESTBED__SCOPE_RABBITMQ_PASSWORD` | Required SCOPE broker and RabbitMQ client password |
| `IOC_TESTBED__SCOPE_CLICKHOUSE_PASSWORD` | Required SCOPE ClickHouse store and telemetry client password |
| `IOC_TESTBED__SCOPE_NEO4J_PASSWORD` | Required SCOPE Neo4j graph-store password |
| `IOC_TESTBED__CF_MGMT_ADMIN_USER_PASSWORD` | Required CF Management `admin` login password |
| `IOC_TESTBED__CF_UI_NEXTAUTH_SECRET` | Required CF UI authentication/session secret |
| `IOC_TESTBED__SCALE_DB_HOST`, `IOC_TESTBED__SCALE_DB_INTERNAL_PORT` | `ioc-testbed-db`, `5432`, application clients and ensure job |
| `IOC_TESTBED__SCALE_DB_USER`, `IOC_TESTBED__SCALE_DB_BOOTSTRAP_DB` | `testbed`, `testbed`, database bootstrap identity/root database |
| `IOC_TESTBED__CF_MGMT_DB_NAME`, `IOC_TESTBED__SCOPE_API_DB_NAME`, `IOC_TESTBED__CFN_AUDIT_DB_NAME` | `cfn_mgmt`, `cognition_store`, `cfn_audit`; one shared bootstrap list |
| `IOC_TESTBED__SCOPE_RABBITMQ_HOST`, `IOC_TESTBED__SCOPE_RABBITMQ_INTERNAL_AMQP_PORT`, `IOC_TESTBED__SCOPE_RABBITMQ_INTERNAL_MANAGEMENT_PORT` | `ioc-testbed-rabbitmq`, `5672`, `15672`, worker and bridge initialization |
| `IOC_TESTBED__SCOPE_RABBITMQ_USER` | `testbed`, broker and clients |
| `IOC_TESTBED__SCOPE_CLICKHOUSE_HOST`, `IOC_TESTBED__SCOPE_CLICKHOUSE_INTERNAL_HTTP_PORT`, `IOC_TESTBED__SCOPE_CLICKHOUSE_INTERNAL_NATIVE_PORT` | `ioc-testbed-clickhouse`, `8123`, `9000`, clients and initialization |
| `IOC_TESTBED__SCOPE_CLICKHOUSE_NATIVE_ENDPOINT` | `tcp://ioc-testbed-clickhouse:9000`, collector; change alongside host/port when replacing the store |
| `IOC_TESTBED__SCOPE_CLICKHOUSE_USER`, `IOC_TESTBED__SCOPE_CLICKHOUSE_DATABASE` | `testbed`, `default`, clients/collector/bridge |
| `IOC_TESTBED__SCOPE_NEO4J_HOST`, `IOC_TESTBED__SCOPE_NEO4J_INTERNAL_BOLT_PORT`, `IOC_TESTBED__SCOPE_NEO4J_DATABASE` | `ioc-testbed-neo4j`, `7687`, `neo4j`, API/worker; username is `neo4j` |
| `IOC_TESTBED__SCOPE_NEO4J_URI` | `bolt://ioc-testbed-neo4j:7687`, worker; change alongside host/port |
| `IOC_TESTBED__SCOPE_EVENT_EXPORTER_ENDPOINT` | `http://ioc-testbed-event-exporter:4417`, collector |
| `IOC_TESTBED__SCOPE_EVENT_EXPORTER_CONFIG_FILE` | `./compose/scope/event-exporter/config.yaml`, event filters and callback URLs |
| `IOC_TESTBED__CE_TEMPLATE_HOST`, `IOC_TESTBED__CE_TEMPLATE_NAME`, `IOC_TESTBED__CE_TEMPLATE_DECISION` | `ioc-testbed-ce-template`, `template-ce`, `allow`; advertised host for all Template interfaces |
| `IOC_TESTBED__CE_DEMO_GRPC_ADDRESS`, `IOC_TESTBED__CE_DEMO_HEALTH_URL`, `IOC_TESTBED__CE_DEMO_NOTIFICATION_URL` | `ioc-testbed-ce-demo:18001`, `http://ioc-testbed-ce-demo:18000`, same HTTP base; advertised addresses |
| `IOC_TESTBED__CE_DEMO_NAME`, `IOC_TESTBED__CE_DEMO_CONFIG_FILE` | `demo-ce`, included example policy path |
| `IOC_TESTBED__CF_MGMT_LOG_LEVEL` | `INFO`, CF Management logging |
| `IOC_TESTBED__CFN_LOG_LEVEL` | `INFO`, CFN logging |
| `IOC_TESTBED__CE_DEMO_LOG_LEVEL` | `INFO`, Demo CE logging |

An independently started CFN uses the same database credentials as the managed
CFN. The first column below contains the CFN image's container environment names;
the other columns show the corresponding testbed settings and defaults.
Choose the address for where the process runs:

| CFN setting | Process on the host | Container on `ioc-testbed` |
| --- | --- | --- |
| `POSTGRES_HOST` | `localhost` (published on `127.0.0.1`) | `ioc-testbed-db` (`IOC_TESTBED__SCALE_DB_HOST`) |
| `POSTGRES_PORT` | `5456` (`IOC_TESTBED__SCALE_DB_PORT`) | `5432` (`IOC_TESTBED__SCALE_DB_INTERNAL_PORT`) |
| `POSTGRES_USER` | `testbed` (`IOC_TESTBED__SCALE_DB_USER`) | Same |
| `POSTGRES_PASSWORD` | `IOC_TESTBED__SCALE_DB_PASSWORD` from this folder's `.env` | Same |
| `POSTGRES_AUDIT_DB` | `cfn_audit` (`IOC_TESTBED__CFN_AUDIT_DB_NAME`) | Same |

Use the configured values when overriding these defaults. In particular,
`IOC_TESTBED__CFN_AUDIT_DB_NAME` selects the CFN audit database; it is passed to CFN as
`POSTGRES_AUDIT_DB`. The standalone container helper derives the username,
password, database and in-network endpoint from the same rendered CFN
configuration, so you do not need to supply credentials separately.

File overrides must resolve inside this folder, including after resolving symlinks.
Startup requires the selected files to exist. Render/pull permit missing private
files inside the folder. `task check:offline` uses public fixtures, does not read `.env`,
and does not contact the daemon or registry, pull images or install packages.
`task config` is intentionally a full configuration dump; do not share its output.

For a host-run replacement use `host.docker.internal`, provided through
`host-gateway`. On Linux the process must listen on an address reachable from the
Docker bridge; binding only to host loopback is insufficient. Docker Desktop
forwards host connections differently and normally supports host loopback.

## Verify an independent CFN replacement

This scenario uses published images only and leaves the replacement outside the
Compose project. Begin with a healthy default Template installation:

```sh
task health
uv run --no-project --no-config --no-env-file --python 3.11 python scripts/cf-verify-registration.py
```

Record the printed `cfn_id`. Then:

```sh
task up IOC_TESTBED__EXCLUDE=cf.cfn
external_cfn_id=$(uv run --no-project --no-config --no-env-file --python 3.11 python scripts/external-cfn.py)
```

The helper refuses to start while a managed project CFN container is present.
It reads the effective published CFN image and only that service's actual
environment from `task config`. It starts the container on `ioc-testbed` with
alias `ioc-testbed-cfn`, preserving the configured CFN identity and database/
Management endpoints. It sets no Compose project label and publishes no host
ports. Do not have a second container using that reserved alias.

Wait for its native Management registration. Check diagnostics from the managed
Management container, without probing Docker DNS from the host:

```sh
task health IOC_TESTBED__EXCLUDE=cf.cfn
```

After the external probe first succeeds, record the readiness time:

```sh
replacement_ready=$(uv run --no-project --no-config --no-env-file --python 3.11 python -c 'from datetime import datetime, timezone; print(datetime.now(timezone.utc).isoformat())')
```

If Template missed its one startup registration attempt, explicitly restart it:

```sh
template_id=$(docker ps -q --filter label=com.docker.compose.project=ioc-testbed --filter label=com.docker.compose.service=ce-template)
docker restart "$template_id"
```

Allow a few seconds for the component to update its reported state, then check
the API using the baseline CFN ID you recorded:

```sh
task health IOC_TESTBED__EXCLUDE=cf.cfn
uv run --no-project --no-config --no-env-file --python 3.11 python scripts/cf-verify-registration.py --cfn-id '<baseline-cfn-id>' --since "$replacement_ready"
```

This checks the API-reported Default Workspace association, unchanged CFN
identity, Template's enabled/`online` state and `last_seen` later than replacement
readiness. The timestamp comparison is limited to Management's reported data;
it does not independently establish a particular internal probe or message path.
An old `online` state alone does not satisfy `--since`. If `last_seen` has not
advanced, wait and rerun the check. Restart Template as above if it missed its
startup registration.

```sh
task down
docker inspect --format '{{.Id}} {{.State.Status}}' "$external_cfn_id"
docker network inspect ioc-testbed --format '{{.Name}}'
docker volume ls --filter label=com.docker.compose.project=ioc-testbed
```

The external container must still exist: shutdown never targets it. It may react
to the loss of its dependencies under its own lifecycle behavior. Remove only
the exact container created by this scenario before returning to the managed CFN:

```sh
docker rm -f "$external_cfn_id"
task up
```

## Ownership and extension points

`ioc-testbed` is one logical Compose project. Two copies using that project name
manage the same installation. Use one active copy and run `task down` before
moving it. `down`, `logs` and `delete` select containers by project labels without a working
`.env` or successful startup render. `status` loads the folder's configuration
to apply the health selection and registration checks. `down` retains registrations,
volumes and the external shared network, including independently attached clients.
`down` retains volumes and the network; `task delete` removes project volumes
after confirmation (see [Credentials and starting fresh](#credentials-and-starting-fresh)).

[components.yaml](components.yaml) maps stable units to fragments, services,
artifacts, daemon/job roles and initialization prerequisites. `compose/infra/`,
`compose/cf/`, `compose/scope/` and `compose/ces/<name>/` own their configuration
and jobs. [scripts/](scripts/) holds shared orchestration. New components can add
fragments, catalogue entries and version pins using the same selectors and
network contract. Additional Compose groups and chart metadata can be added
alongside these without conflating image versions with chart versions.
