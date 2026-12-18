<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# IoC testbed

A portable Compose platform consuming published images. This folder contains
its own configuration, initialization, tooling and documentation; it can be copied
into another repository or used on its own.

The installation includes CF Management, UI and CFN; full SCOPE analytics, UI
and workers; SCOPE's CF integration API, Cognition Store and event exporter;
Template, Demo and optional RADAR CE overlays; Postgres/AgensGraph/pgvector, RabbitMQ, Neo4j,
ClickHouse, Redis and OTel. Template is the default CE. Optional
[MAS bundles](#independent-mas-runner) use their own native configuration,
canonical identity mapping and Proxy installation under `private/mas/<instance>/`.
Their images may be published or explicitly selected
[prebuilt local images](#local-app-images), built outside the runner and pinned
by image ID. Platform tasks run independently of those apps. SCOPE Lite
is outside this installation.

SCOPE follows `backend-v1.2.0`: API and worker images use `1.2.0`, the full UI
uses its separately versioned `1.1.0`, and the CF integration API/exporter use
`0.2`. Copied configuration and scripts have pinned public sources and licence
information in [SCOPE deployment assets](compose/scope/UPSTREAM.md).

| Unit | Responsibility |
| --- | --- |
| `scope.backend`, `scope.redis` | Full analytics API and internal response cache |
| `scope.ui`, `scope.gateway` | Full dashboard and browser API routing |
| `scope.ingestion` | Normalization and embedding in one worker bundle |
| `scope.semantic-analysis` | Grouping, hierarchical grouping, analysis and intelligence |
| `scope.eval` | MCE and stateful evaluation |
| `scope.cognitive-failure` | Session-level LLM failure judge |
| `scope.cognition-protocols` | Cognition-protocol detection/evaluation |
| `scope.session-end-trigger` | Publishes completed sessions to ingestion |
| `scope.clickhouse-init` | Analytics schema initialization |
| `scope.api`, `scope.event-exporter` | CF-specific API/Cognition Store and event delivery |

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

Allocate at least 6 GiB to Docker for SCOPE, plus capacity for CF and the selected
CEs. Session volume and concurrent model analyses increase memory requirements.

On macOS use Docker Desktop. On Windows run the commands inside WSL2 with Docker
Desktop's WSL integration and the other tools installed inside WSL. On Linux use
Engine and the Compose plugin, with access to the Docker socket. Task uses uv
to select Python 3.11, downloading it on first use if needed. No manual Python
installation, Python packages, virtual environment or source builds are required.
The uv commands disable project and configuration discovery and dotenv loading;
Platform tasks load this folder's `.env` with the precedence described below.
The optional MAS helpers load only the explicitly selected app's configuration.
An active compatible Python 3.11 environment may supply the interpreter; uv does
not install packages into it.

The CF integration API uses `linux/amd64` here; ARM machines need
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
the CF admin password and UI authentication respectively. The file is never
created automatically.

Full SCOPE also needs access to a generation model and an embedding model through
an OpenAI-compatible provider or gateway. Obtain the model names, base URL and
key from that provider and set these entries in the copied `.env`:

```dotenv
IOC_TESTBED__SCOPE_LLM_MODEL_NAME=<generation-model>
IOC_TESTBED__SCOPE_EMBEDDING_MODEL_NAME=<embedding-model>
IOC_TESTBED__SCOPE_LLM_GATEWAY_BASE_URL=https://<provider-host>/v1
IOC_TESTBED__SCOPE_LLM_GATEWAY_API_KEY=<provider-key>
```

One gateway supplies both models. An empty base URL selects
`https://api.openai.com/v1`; set the base URL for other providers. The embedding
client requires a nonempty key. For an unauthenticated local gateway, set
`IOC_TESTBED__SCOPE_LLM_GATEWAY_API_KEY=unused`. Replace angle-bracket examples
with actual provider values; exact template markers such as `change-me` and
`<provider-key>` are rejected.
A gateway on the host is reachable from containers through `host.docker.internal`;
`localhost` inside a container refers to that container.

`IOC_TESTBED__SCOPE_EMBEDDING_DIMENSIONS` defaults to `1024`, as in the released
SCOPE deployment. Choose a model supporting shortened vectors or set `0` for its
native dimension. Keep the chosen model/dimensions consistent with stored graphs.
The model settings are required only by selected model-backed worker bundles;
the APIs use them optionally for on-demand metrics. The cognitive-failure worker
uses the included LLM-judge configuration. Stateful trajectory metrics remain
opt-in in `compose/scope/config/stateful_eval_config.yaml`.

Offline checks and `task check` do not invoke model providers. The running workers
perform the configured model analyses when processing sessions.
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
The full SCOPE dashboard and analytics API gateway are at <http://localhost:8083>;
`task status` displays the configured SCOPE dashboard and REST API URLs. The CF-specific SCOPE API
remains on port 8081, while the full backend and Redis are internal services.
The verification script requires Management's API to report the configured CFN's
Default Workspace association and an enabled, online Template CE. The public
offline checks were exercised with uv 0.8.15, Python 3.11.13, Task 3.53.1 and Compose
2.39.2; live readiness must be checked on the configured Docker installation.

## Commands and selection

Run commands from this folder:

| Command | Behavior |
| --- | --- |
| `task up` | Reconcile the selected project services and wait for managed readiness |
| `task init` | Repeat applicable database and telemetry schema jobs against configured endpoints |
| `task health` | Check selected managed daemons/jobs and the external-CFN probe when applicable |
| `task status` | Group selected managed readiness by unit ID, with CF registration and browser URLs |
| `task status:watch` | Refresh a read-only terminal table of platform units |
| `task logs IOC_TESTBED__UNIT=cf.cfn` | Last 100 log lines for that unit; omit IOC_TESTBED__UNIT for all project containers |
| `task pull` | Pull selected published images |
| `task delete` | Show project containers/volumes and permanently remove them after typing `delete` |
| `task config` | Print the selected Compose JSON; **includes secrets** when configured |
| `task check` | Public fixtures, grouped configuration validation, then live checks when the stack is running |
| `task check:offline` | Public-fixture scans, renders, selection/readiness and relocation checks |
| `task down` | Remove project containers, retaining volumes and the shared network |
| `task run:full-mas`, `task mas:status`, `task proxy:logs`, `task mas:down` | Optional [independent MAS helpers](#independent-mas-runner); require the app/instance arguments documented there |

`task check` runs public fixture checks, then validates this folder's effective
configuration with one **Secret validation** row and one **Mandatory parameters**
row. Missing, blank or placeholder values are listed together at the end of that
validation, with each setting named once and no values displayed. Secret names
are recognized by suffixes such as `_PASSWORD`, `_PASS`, `_TOKEN`, `_API_KEY`,
`_SECRET`, `_PRIVATE_KEY`, `_ACCESS_KEY`, `_CLIENT_KEY`, `_SECRET_KEY` and
`_CREDENTIALS`. Required inputs and optional secrets belong to component entries
in `components.yaml`; requirements respect selection/exclusions. Optional secrets
may be unset, but a supplied exact template marker (`change-me`, `changeme`,
`change_me` or a whole `<...>` value) is rejected. Other opaque values are not
restricted by a common password/provider format. Adding a secret input requires
declaring its required/optional component usage, so new secrets cannot silently
bypass validation. These are configuration checks, not provider authentication.

When project containers are absent or all are stopped/unstarted (`created`,
`exited` or `dead`), online validation prints **Skipped (stack offline)**. An unavailable Docker runtime also produces an explicit skip. Local
configuration is still validated in either case. If any project container is
running, restarting, paused or otherwise active, live readiness and credential checks run; a partial/unready stack,
rejected credentials or configuration drift makes the command fail. Use
`task health` for a strict readiness check. The command needs this folder's `.env`
and the Docker CLI/Compose plugin; it can run before `task up`. Each performed
result ends with a green `✓` or red `✗`; skips are yellow. Runtime diagnostics
report all results so multiple mismatches are visible.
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
| `IOC_TESTBED__SCOPE_CLICKHOUSE_PASSWORD` | Authenticated HTTP `SELECT 1`, then database table-metadata loading |
| `IOC_TESTBED__SCOPE_NEO4J_PASSWORD` | Authenticated transactional HTTP `RETURN 1` |
| `IOC_TESTBED__CF_MGMT_ADMIN_USER_PASSWORD` | Admin login and session check through the selected UI's public NextAuth API |
| `IOC_TESTBED__CF_UI_NEXTAUTH_SECRET` | Matches the running UI configuration; it is a session signing/encryption secret |

ClickHouse initialization and `task check` also require database table metadata
to load successfully. A schema-loading failure is reported separately from valid
credentials; `SELECT 1` alone cannot establish that telemetry can be stored.
These checks do not replace sending a completed instrumented session and verifying
its ingestion and analysis.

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
Links are configured in `components.yaml`. The `scope.ui` browser URL and
`scope.backend` API URL use `scope.gateway`'s published port (default
`http://localhost:8083` and `http://localhost:8083/api/v1`). Routed links are
omitted when their component or gateway is excluded. Selected RADAR units display
`ce.radar.api_url` (default `http://localhost:9100`) and `ce.radar-ui.url`
(default `http://localhost:9101`) in the `ces` section. Additional SCOPE and CE
interfaces can declare links in the same catalogue. Links omit embedded
credentials, query strings and fragments.

The `cf.registration` section runs `cf-verify-registration.py` with the effective
settings. Registration checks use only Management's documented HTTP API:
`GET /api/cognition-fabric-nodes`,
`GET /api/cognitive-fabric-node/{id}/workspaces` and
`GET /api/cognition-engines?cfn_id=...`. They match `IOC_TESTBED__CFN_NAME` and
Default Workspace against these HTTP responses, then list every CE registered
on that CFN. The check's subject, origin and required participants are declared
in `components.yaml` under `status_checks`.
When Management is excluded, registration is `Not applicable`. If another required
participant is outside the managed selection, registration shows `Not checked`
with the missing unit IDs and does not affect the status exit code. The
standalone verification script remains available for an external replacement.

Status displays `Registered`, the CFN name, and a `ces` list with each CE's
`name`, `version`, `status` and `enabled` flag. A uniquely matching testbed CE
adds its `unit` ID (for example `ce.demo`), including when deselected or excluded;
`name` remains its actual Management registration name. Matches use the resolved
Compose registration names, including custom names. Unknown or ambiguous names
keep their registered names without an invented unit ID. These are API-reported observations,
not proof of recent communication or an end-to-end data flow. No age threshold
or automatic probe retry is applied. Each selected managed CE must have exactly
one enabled, online version with its configured name (`CE_NAME` for Template/Demo,
`IOCCE_CE_NAME` for RADAR); missing, offline,
disabled or ambiguous registration makes status fail. Other registered CEs and
disabled historical versions remain visible as information, without probing
excluded components. With no selected CEs, an empty list is valid. API access errors
are reported as `Unavailable`. Requests have five-second timeouts and the status
helper has a twenty-second limit. HTTP redirects are not followed.
Use Management to disable or remove obsolete versions and leave one intended
version enabled.
Image tags are not interpreted as CE registration versions.
The CFN URL uses an explicit `IOC_TESTBED__CFN_URL` when set, otherwise its
actual or configured published HTTP port. It is shown under `cf.cfn.api_url`.
An explicit override is the address used by Management/CEs and is shown as
configured; a container-network address may not be reachable from the host.
As with other displayed URLs, embedded credentials, query strings and fragments
are omitted.

The standalone script uses Management's configured published host port; override
it with `--api-url https://management.example.test` when needed. Status uses the
displayed Management API address. Use the same settings as startup; when running
the script directly, export settings supplied as Task command-line assignments.
Its default mode and `--report` retain the single Template CE record, selecting
the unique enabled version when several versions share the configured name.
`--report-ces` supplies the full list used by status, including disabled versions.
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
task up IOC_TESTBED__CES=template,radar
task config IOC_TESTBED__CES=demo
task config IOC_TESTBED__CES=
task up IOC_TESTBED__EXCLUDE=cf.cfn
task config IOC_TESTBED__CES=template,demo IOC_TESTBED__EXCLUDE=scope.ingestion,ce.demo
task pull IOC_TESTBED__CFN_TAG=2026-12-14-5bc422a
```

`IOC_TESTBED__CES` accepts `template`, `demo`, `radar`, a comma-separated combination or an explicit
empty value. `IOC_TESTBED__EXCLUDE` accepts comma-separated groups `cf`, `scope`, or units
`cf.mgmt`, `cf.cfn`, `cf.ui`, the daemon unit IDs in the SCOPE table above, and
`ce.template`, `ce.demo`, `ce.radar`, `ce.radar-ui`. RADAR's UI follows the `radar`
selector; `radar-ui` is not a CES value. Initialization jobs cannot be excluded individually. Shared infrastructure is
always managed. Unknown IDs
fail before mutations. Excluded services are removed from the selected Compose
model and cannot be started through dependencies. Their endpoint configuration
and stored registrations remain available to replacements.

Worker exclusions mean an external replacement consumes the same tagged queues.
Producer routing stays unchanged; excluding a bundle does not disable that
analysis. Without a replacement, notifications can remain unconsumed/backlogged
or be dropped where no queue exists. An `Excluded` status does not establish that
an external consumer is running. Each worker bundle is one exclusion unit; its
individual worker threads are not separate managed containers.

Exclusions supplied on the command line apply to that invocation: repeat them
on `up`, `init`, `health`, `status`, `pull`, `check` and `config`, or set them in `.env`.
`task init` repeats the selected database and telemetry schema jobs against the
configured endpoints; their infrastructure prerequisites must be running first.
`health` reports incomplete jobs. Unprobed excluded units appear as `External <unit>` rows with a yellow `Not probed` status; health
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
The `proxy-*` entries are pins for the optional MAS helpers. Their overrides
belong to the selected MAS instance dotenv or `--set`, as documented in the
[MAS guide](#independent-mas-runner); platform `.env` and exports do not configure them.
Those helpers use the isolated, hash-locked public `ioc-proxy-cli==0.8.2`.
Its Envoy reference is fixed to `envoyproxy/envoy:contrib-v1.38.0`; selecting a
different Envoy image fails explicitly. Public CLI logs are snapshots, and the
CLI owns its controller/storage lifecycle. See the MAS guide for first-use tool
installation and `task check:mas-cli` public fixture probes without enrollment.

## Independent MAS runner

The platform and each MAS have separate configuration and lifecycle. Platform
`up`, `status`, `check`, `down` and `delete` do not load application dotenv files
or manage MAS containers. Run the commands below from `testbed/`.

### MAS prerequisites

Install Docker Engine/Desktop with Linux containers (Engine 25.0+ and the
Compose plugin 2.24.4+), Task 3.53.1+ and uv 0.8.15+:
[Docker](https://docs.docker.com/engine/install/),
[Desktop](https://docs.docker.com/desktop/),
[Compose](https://docs.docker.com/compose/install/),
[Task](https://taskfile.dev/installation/),
[uv](https://docs.astral.sh/uv/getting-started/installation/).
On macOS use Docker Desktop; on Windows use WSL2 and Docker Desktop's WSL
integration. The native MCP ingress guard requires Linux BPF support and Docker
permission to grant `NET_ADMIN` and `BPF`. Startup fails if those facilities are
unavailable; disabling the guard is not a supported setup.

First complete [platform setup](#setup). The optional MAS helper uses uv's
isolated Python 3.11 launcher and does not require a Python virtual environment
or manually installed Python packages.
Published images need no application source or builds. Apps without a published
image can explicitly select a [prebuilt local image](#local-app-images).
The first MAS launch installs `ioc-proxy-cli==0.8.2` and its complete locked
dependency set into a private tool environment under `.local/tools/`. Installation
uses published wheels with mandatory hashes from `requirements-mas.lock`; no
packages are added to an activated environment or system Python. The selected
tool is saved per instance and reused for status, logs and retirement. Platform
commands do not install this optional tool.

First use requires access to PyPI or an approved package mirror. To use a mirror,
set `UV_DEFAULT_INDEX` and optional additional indexes in `UV_INDEX`. Bootstrap
also accepts `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY` and their
lowercase equivalents, plus `SSL_CERT_FILE`/`SSL_CERT_DIR` for certificate trust.
These settings are used only for tool installation, never passed to application
or Proxy containers. Index credentials are not printed. Hash checking and
wheel-only installation remain mandatory with mirrors. See the
[uv index variables](https://docs.astral.sh/uv/reference/environment/#uv_default_index).

Shared Proxy images support Linux amd64 and arm64; app images must support the
daemon's native architecture. Each instance has its own public CLI installation
scope.
The recipe's healthcheck `start_interval` requires Engine API 1.44 (Engine 25+).

### Launch and inspect a MAS

Prepare a self-contained bundle under `private/mas/<instance>/` using the
[onboarding skill](#agent-guided-mas-onboarding) or the
[bundle contract](skills/mas-onboard/references/app-bundle.md). The bundle declares
its own images, native settings, Compose services and canonical identities. It
needs a saved CF MAS and an associated enabled, online CASA CE for enforcement.
Configure only the settings required by that app. If its `.env` does not yet
exist, copy its `.env.example` to `.env` and set the required values; do not copy
the platform dotenv or another app's credentials.

For a bundle prepared as `support-one`:

```sh
task run:full-mas -- --app private/mas/support-one --instance support-one
```

The helper validates native Compose inputs and identities, checks the public CFN
API, and runs the CLI's public `doctor`, `compatibility` and `plan` checks. It
pulls published images, verifies opted-in local images, starts prerequisite app
helpers, calls public `proxy-up` and waits for the app's declared readiness URL.
It stays in the foreground; Ctrl+C requests public `proxy-down` before stopping
this app. If retirement cannot be confirmed, inputs/resources remain for retry.
Each public startup/retirement command has a 600-second launcher deadline.
`--timeout` controls only the subsequent app readiness wait (180 seconds by
default, 1–600 allowed). Inspection commands have a separate 90-second bound.

From another terminal:

```sh
task mas:status -- --instance support-one
task proxy:logs -- --instance support-one
task mas:down -- --instance support-one
```

`proxy:logs` prints a public CLI snapshot; add `--tail 200` after the task's `--`
to change the line count (1–10000). It does not follow logs. `mas:status` includes
the public CLI result without interpreting undocumented controller fields.
Readiness establishes startup availability; verify real enforcement, audits and
SCOPE/RADAR telemetry separately through the app's supported interactions.

### MAS configuration and simultaneous instances

`--app` identifies an app directory containing `mas.json`. Its `.env` is the
default configuration file. `--env-file` and `--identity-file` select independent
files for another instance; explicit file arguments are relative to `testbed/`,
while file references inside `mas.json` are relative to the app directory.
Precedence is app/Compose defaults, selected dotenv, then explicit `--set`
overrides. Ambient application exports are not an implicit configuration source.
To use a shell value, pass it explicitly through `--set`; prefer dotenv files
for credentials. The testbed-owned dotenv reader follows Compose-style quoting,
whitespace, comments and escaping, with `=` or `:` separators. It treats dollar
signs and variable expressions literally and never performs shell execution or
ambient-variable expansion. It therefore is not a Compose interpolation engine;
Compose resolves the app recipe separately using the selected literal values.

For another instance, prepare its own native dotenv, canonical mapping, MAS
onboarding, free host ports and nonoverlapping networks, then launch it
in a separate terminal:

```sh
task run:full-mas -- --app private/mas/support-two --instance support-two \
  --env-file private/mas/support-two/alternate.env \
  --identity-file private/mas/support-two/alternate-identities.json
```

Every workload reference in that mapping must use `ioc-testbed-mas-support-two`.
Use the MAS UUID whose onboarding/tracing identities actually match that app
deployment. Different app directories use exactly the same helper interface.
The instance name controls project, lock and private state; it does not select
the app or its UUID. Duplicate active instance names and occupied ports fail.
Stopping one instance does not stop any other instance or the platform.
Testbed instance selectors allow up to 48 characters. The CLI's public
validation permits 1–40 lowercase letters, digits or hyphens starting with a
letter, so longer instances get a deterministic shortened CLI installation name.
Their `ioc-testbed-mas-INSTANCE` project and canonical workload references stay
unchanged.

Status, logs and shutdown read the named installation's saved configuration.
They do not require re-entering model credentials or selecting the app again:

```sh
task mas:down -- --instance support-one
task mas:down -- --instance support-two
```

Then stop or delete the platform deliberately if desired. Platform `delete`
does not erase MAS Proxy resources. The upstream CLI owns its controller,
storage and recovery; an idle controller and persistent data may remain after
successful retirement. The testbed does not stop or remove those resources.
It uses documented public commands only.

Each instance saves testbed-owned `installation.env`, `identities.json`,
`proxy-inputs/setup.yaml` and `instance.json` under `.local/mas/<instance>/`.
The config selects a separate `proxy-state/` directory, which belongs to the
CLI and must be treated as opaque. Keep the saved inputs and state for restart,
status and shutdown while the app is managed. Completed
[offboarding](#agent-guided-mas-offboarding) removes its private launch bundle.
Retire instances through `mas:down` before any relocation.
Generated tool environments and saved installations contain absolute paths and
are not relocatable. To use another location, copy the source tree without
`.local/` and create fresh instance inputs there. Keep the original installation
at its original location for management of upstream-retained resources. Do not
edit or inspect generated Proxy state to drive cleanup.

Choose nonoverlapping networks with enough container addresses for each app's
helpers, agents and runtime needs. Distinct Compose project names do not prevent
explicit IPv4 subnet overlap. If the bundle exposes native network settings,
change them in that app's dotenv or with `--set`; no universal app network or port
variable is required. The shared `ioc-testbed` network is external. Proxy-generated
networks use the upstream runtime's allocation. To change an instance's declared
subnets, retire it with `mas:down` and relaunch with the selected inputs; the
runner does not resize existing networks or change Docker's global address pools.

### Manual MAS bundles

The [bundle reference](skills/mas-onboard/references/app-bundle.md) defines the
app descriptor, image entries, canonical identities, native settings and generic
Proxy Compose scaffold. These are the same data files the onboarding skill
produces; no per-app Python adapter or central app registry is required.

Save the app's declaration through CF UI's JSON onboarding mode (default
`http://localhost:9001`) or the Management API. The
[Management reference](skills/mas-onboard/references/management-api.md) describes
workspace resolution, duplicate checks, create/readback requests and supported
metadata/topology. Confirm an enabled, online CASA CE is associated on the
workspace's CFN. Read the returned MAS UUID and each MCP server's `id` by its exact
server name, through the UI or
`GET {cfn_url}/api/multi-agentic-systems/<MAS_UUID>?metadata=true`
(`cfn_url` defaults to `http://127.0.0.1:9002`). Populate the canonical identity
file with those returned IDs and the app's exact runtime agent IDs and project/
service references. An agent's storage UUID is not its runtime `agent_id`.

First meet the upstream [agent onboarding prerequisites](https://github.com/ioc-project/enforcement-proxy/blob/ioc-proxy-cli-v0.8.2/portal/docs/quickstart/agent.md).
Each enrolled Linux workload needs `/bin/sh`, `/bin/sleep`, `/bin/readlink`,
private PID namespaces and an effective healthcheck. Its clients must consume
the generated `HTTP_CA_FILE`, `HTTP_CERT_FILE` and `HTTP_KEY_FILE` trust settings.
Declare supported connections through `A2A_HTTP_URLS`, `MCP_SERVER_URL`, and
`AI_GATEWAY_BASE_URL` or `OPENAI_BASE_URL`, with canonical provider mappings.
Propagate A2A observation metadata, MCP `params._meta.traceparent` and model HTTP
`traceparent`, and provide application evidence through the documented telemetry
contract. Static compatibility and an open HTTP port cannot establish these
application obligations; verify real enforcement and audit behavior separately.

Create a directory under `private/mas/<instance>/` with:

- `compose.yaml` using prebuilt images, its native `.env.example` and required assets.
- `versions.yaml` using the bundle reference's `images` schema. Full image
  references override per-image tags. App-specific override names are app-owned.
- A canonical identity JSON using `workspace`, `mas_id`, `workloads` and optional
  `external_destinations`. Workloads identify Compose project/service and either
  `kind=agent`/`agent_id` or `kind=mcp_server`/`mcp_server_id`. An external
  destination's `setting` names the app's native URL variable; its `agent_id`
  is not an onboarded agent.
- A version-1 `mas.json` declaring `compose_file`, `versions_file`,
  `identity_file`, `prepare_services`, and `readiness` (`service`, container
  `port`, HTTP `path`). Optional fields are `trusted_ingress_peers`, `cfn_url`,
  `application_id`, `platform_variables`, `proxy_environment`, `management_url`
  and `scope_url`.

`prepare_services` lists the recipe's prerequisite services. The controller
owns mediated workload activation. Keep mapped agents on private mediated
networks, expose app APIs only on loopback, and configure the Proxy's network
anchor/telemetry relay to join external network `ioc-testbed`. Native Envoy
integration retains its sidecar/WASM installers and MCP guard where applicable;
the bundle reference describes these contracts. The named readiness port must have
exactly one host binding. All source/configuration paths remain inside testbed;
bind sources, build contexts and fixed `container_name` values outside these
rules are rejected. All image overrides still require explicit versions.
Use explicit Compose `environment` entries resolved from the selected app dotenv;
source `include`, `extends`, `env_file` and `build` entries are rejected before
Compose can read additional files. Named volumes use the local driver without
host-bind/custom-driver options; host/foreign-container namespaces and inherited
container filesystems are outside this helper's recipe contract.

No per-app Python adapter, central application registry, forced application
variable prefix or platform dotenv changes are required. The shared helper
consumes these files. MAS apps can also use their own launch tooling and connect
to the existing public CFN/telemetry interfaces directly.

### Local app images

Published images are the default. For an app with source but no published image,
build and load its image beforehand into the same Docker daemon/context used by
the runner. The runner never builds images. Use the daemon's native Linux
platform (`linux/amd64` or `linux/arm64`); `docker info --format
'{{.OSType}}/{{.Architecture}}'` reports it (`aarch64` means `arm64`, `x86_64`
means `amd64`). For example, from your application source directory, with its
documented Dockerfile/context and the appropriate platform:

```sh
docker build --platform linux/arm64 --file Dockerfile --tag example-mas:local-abc1234 .
docker image inspect --format '{{.Id}}' example-mas:local-abc1234
```

If the Dockerfile requires a target, add its documented `--target`. Docker Engine/
Desktop supplies `docker build`. Alternatively install
[Buildx](https://docs.docker.com/build/install-buildx/) and use
`docker buildx build --load` with the same options; `--load` makes the result
available to the local daemon instead of leaving it only in a builder cache.

Opt in separately for each app-owned image in the app's `versions.yaml`, using
the exact `Id` returned by inspect on that daemon/context:

```yaml
images:
  app:
    repository: example-mas
    tag: local-abc1234
    tag_variable: EXAMPLE_MAS_TAG
    image_variable: EXAMPLE_MAS_IMAGE
    source: local
    image_id: sha256:<64-lowercase-hex-digits-from-inspect>
```

The example ID is a placeholder. `source` accepts exactly `published` or `local`;
omitting it means `published`. Local entries require `image_id` matching
`sha256:` followed by 64 lowercase hex digits. Published entries must omit
`image_id`. App helpers may opt in too; shared platform/Proxy images remain
published. Duplicate references must agree on source and local ID.

Compose services use the entry's resolved image variable as usual. Local-image
services must omit `pull_policy` or use `missing` or `never`; refreshing/build
policies are rejected. `build`, `include`, `extends` and source `env_file` remain
forbidden. Images still need explicit versions: `latest`, `main` and `dev` are
rejected for both sources. A full-reference override wins over a tag override
but preserves the entry's source and ID requirement.

Launch with the same `task run:full-mas -- --app <app-directory> --instance
<instance>` command after onboarding and configuring the bundle. The runner
checks a local image's existence, ID and native OS/architecture before tool
installation or preflight and checks it again before helpers/Proxy activation.
It never pulls that reference. Missing images must be built/loaded first; an ID
or platform mismatch requires the intended image in the current context. After
a rebuild, daemon/context or image-store change, inspect again and explicitly
update the pin if the reported ID differs. Published entries keep the normal
pull behavior. These checks do not prove application/Proxy compatibility or
prevent another process changing a tag after inspection.

Record the build source/revision, Dockerfile/target, command, platform and
reference/ID in the app bundle README. Keep runtime dotenv and credentials out
of build contexts/layers and command history. Supply any required build-only
secrets using [BuildKit secrets](https://docs.docker.com/build/building/secrets/).

### Shared Proxy images and endpoints

Shared Proxy image overrides are read only from the selected instance dotenv or
explicit `--set` arguments. The helper does not read them from the platform
`.env` or ambient exports, even though their defaults live in the shared
`versions.yaml`. Each full image reference takes precedence over its tag:

| Artifact | Tag override | Full-reference override |
| --- | --- | --- |
| Sidecar | `IOC_TESTBED__PROXY_SIDECAR_TAG` | `IOC_TESTBED__PROXY_SIDECAR_IMAGE` |
| WASM | `IOC_TESTBED__PROXY_WASM_TAG` | `IOC_TESTBED__PROXY_WASM_IMAGE` |
| Controller | `IOC_TESTBED__PROXY_OPERATOR_TAG` | `IOC_TESTBED__PROXY_OPERATOR_IMAGE` |
| MCP guard | `IOC_TESTBED__PROXY_MCP_GUARD_TAG` | `IOC_TESTBED__PROXY_MCP_GUARD_IMAGE` |
| Envoy | `IOC_TESTBED__PROXY_ENVOY_TAG` | `IOC_TESTBED__PROXY_ENVOY_IMAGE` |

CLI 0.8.2 supports the bundled Envoy `envoyproxy/envoy:contrib-v1.38.0`.
An override selecting another Envoy reference is rejected before pulling images
or starting helpers; other Proxy image overrides retain the precedence above.
The upstream [versioned recipe](https://github.com/ioc-project/enforcement-proxy/blob/ioc-proxy-cli-v0.8.2/deployments/compose/enforcement-proxy-runtime/compose.yaml#L28)
defines that Envoy default.

`cfn_url` defaults to host `http://127.0.0.1:9002`; the Proxy defaults to
container DNS `ioc-testbed-cfn:9003`. A telemetry relay can forward to container
DNS `ioc-testbed-otel:4318`. Explicitly configure app endpoints when platform
ports/services differ. The helper requires the existing `ioc-testbed` network,
even for external endpoint overrides; it never creates another platform.

`management_url` and `scope_url` in the app descriptor default to host
`http://127.0.0.1:9000` and `http://127.0.0.1:8081`. The generated public CLI
configuration uses external platform/existing MAS/no managed CE, the exact
`ioc-testbed-mas-INSTANCE` project, the app-only Compose file and
`proxy.images: local` after the launcher has pulled published images and verified
opted-in local app images. The public
[runtime acquisition contract](https://github.com/ioc-project/enforcement-proxy/blob/ioc-proxy-cli-v0.8.2/deployments/compose/enforcement-proxy-runtime/README.md)
requires pre-acquired artifacts rather than implicit pulls/builds during apply.

### MAS checks without enrollment

`task check:offline` runs the platform and MAS fixture checks without installing
the optional CLI, reading real app configuration or accessing live services.
To also install the locked tool and exercise its documented public commands:

```sh
task check:mas-cli
```

This opt-in check generates two synthetic apps with different native settings
and identities, including a 48-character instance with a shortened CLI name and
unchanged canonical Compose project. It checks `doctor`, `compatibility`, `config`,
`images` and startup/retirement plans, including an explicit dotenv selection
with an unselected malformed app `.env`. It requires Task, uv and the Compose
plugin and may download locked wheels. It does not enroll a MAS, pull runtime
images, call a provider or start/stop services. Live enforcement, audits and
telemetry must be verified separately.

To regenerate the tool lock after deliberately selecting a CLI release, run
from `testbed/` and preserve the copyright/SPDX header in the generated file:

```sh
uv --no-config pip compile requirements-mas.in --python-version 3.11 --universal \
  --generate-hashes --only-binary :all: --no-header --no-annotate \
  --output-file requirements-mas.lock
```

Review every resolved version/hash and supported host wheel before using the
updated lock. The launcher checks its supported CLI version and wheel hash.

### MAS troubleshooting

- **Occupied API port:** choose another app port in that instance's dotenv or
  `--set`. The helper does not stop an existing app to take its port.
- **Missing platform/network or CFN identity:** start the platform, verify its
  public URL and onboarding metadata, and check `task status`. UUID placeholders
  and mismatched project/service references must be corrected before launch.
- **Provider failure:** verify the app's native model/base URL/key, access rights
  and current endpoint availability. Restart the named instance after changing
  its config; other instances keep their saved inputs.
- **Docker address pools exhausted:** stop only unused, identified Compose
  projects/networks. Do not remove the shared platform network or another MAS's
  resources. If daemon address-pool settings need changing, plan that maintenance
  separately using [Docker networking guidance](https://docs.docker.com/engine/network/).
- **Guard/kernel/image architecture failure:** find that project's containers
  with `docker ps -a --filter label=com.docker.compose.project=ioc-testbed-mas-NAME`,
  then inspect the selected container with `docker logs CONTAINER_NAME`. Confirm native
  amd64/arm64 images and BPF/NET_ADMIN support. Do not bypass the guard.
- **Incomplete enrollment/startup:** use the named `mas:status` and `proxy:logs`,
  then `mas:down` before retrying. A failed public retirement keeps app helpers
  and Proxy state for retry; no automatic internal repair is attempted. Correct
  the reported public input/endpoint/tool error and repeat the same instance's
  command. Status/log commands can also fail when the CLI cannot inspect an
  incomplete startup. The launcher retains captured CLI diagnostics under its
  own `.local/mas/NAME/proxy-inputs/diagnostics/` directory; treat these files as
  private because upstream output may contain application content. Do not edit
  the Proxy state directory.

  To deliberately release only app helpers while public retirement remains
  unresolved, use the app's own recipe and saved environment. Replace the capital
  placeholders below with its directory, instance, descriptor's `compose_file`
  and only the service names listed in `prepare_services`:

  ```sh
  docker compose --project-directory APP_DIRECTORY \
    --project-name ioc-testbed-mas-INSTANCE \
    --env-file .local/mas/INSTANCE/installation.env \
    -f APP_DIRECTORY/COMPOSE_FILE --profile envoy \
    rm --stop --force HELPER_SERVICE
  ```

  Pass each selected helper as a separate argument. This neither retires the
  Proxy nor removes its resources. Preserve saved inputs and retry public
  retirement after resolving its reported error; do not edit Proxy state.


## Agent-guided MAS onboarding

The included [MAS onboarding skill](skills/mas-onboard/SKILL.md) accepts an app
repository/local source directory, pinned published or explicitly selected local
image, documentation URLs or pasted documentation. It inspects the application's
requirements, asks for missing
evidence or required settings, checks existing CF registrations, and writes an
independent app bundle under the Git-ignored `private/mas/<instance>/` directory.
It uses the Management HTTP API; it requires no CF source or database access.

First complete [platform setup](#setup) and the
[MAS runner prerequisites](#independent-mas-runner), including Docker Engine 25+
for the optional Proxy integration. Use a current
[Codex CLI](https://developers.openai.com/codex/cli/) or
[Claude Code](https://code.claude.com/docs/en/setup) with local file, shell and
HTTP access. On Windows run the agent and testbed inside the same WSL2 environment.
Supply registry/repository access when the selected app requires it. This workflow
uses the agent's configured model; it does not require another model API key for
the onboarding agent. The MAS may require its own provider credentials.

Start the agent from `testbed/`. The tracked wrappers load the same common skill:

| Agent | Wrapper | Invocation |
| --- | --- | --- |
| Codex | `.agents/skills/mas-onboard/SKILL.md` | `$mas-onboard` followed by the app inputs |
| Claude Code | `.claude/skills/mas-onboard/SKILL.md` | `/mas-onboard` followed by the app inputs |

For example, ask it to onboard your MAS from a repository URL and published image,
name the intended Management endpoint/workspace, and provide documentation links.
For source without a published image, explicitly ask it to build a local image,
or provide an already-built local image. It records build provenance and pins the
daemon-reported image ID using the [local-image workflow](#local-app-images).
Building is never an automatic fallback for a missing publication.
If the wrapper is not discovered by the client, explicitly ask the agent to read
the wrapper at its listed path. No root-repository or global agent configuration
changes are needed. Other coding agents can read the common skill directly.

The skill asks plain-text questions when a source/image does not explain the app.
Keep its native provider variable names and enter real keys in the generated
private `.env`. It stops on an existing or plausible matching onboarding until
you choose reuse or another instance. Partial topology is supported; missing
runtime identities or incompatible images are reported as launch blockers.

Its summary includes the saved MAS/MCP IDs, generated files, checks actually run
and a command such as:

```sh
task run:full-mas -- --app private/mas/support-one --instance support-one
```

Generation/onboarding does not start the app automatically. Startup performs the
existing runner's public Proxy preflight. It manages only that instance; platform
tasks and other MAS instances remain independent. Enforcement, audit and telemetry
verification require real interaction after startup.

## MAS integration smoke test

The [MAS smoke-test skill](skills/mas-e2e-test/SKILL.md) demonstrates cooperating
components with one small interaction through any already running MAS. It follows
one representative Proxy → CFN → enforcing-CE handoff and that interaction's
telemetry in SCOPE. It does not sweep app features or component capabilities.

Use the agent setup described under [onboarding](#agent-guided-mas-onboarding).
Start the agent from `testbed/` and identify the running instance, app directory
or canonical MAS/endpoints. Supply a minimal benign request/example if the app's
documentation does not make one clear. External apps do not require a testbed
runner bundle, Docker access or a per-app adapter.

| Agent | Wrapper | Invocation |
| --- | --- | --- |
| Codex | `.agents/skills/mas-e2e-test/SKILL.md` | `$mas-e2e-test` followed by the target |
| Claude Code | `.claude/skills/mas-e2e-test/SKILL.md` | `/mas-e2e-test` followed by the target |

If discovery misses a wrapper, ask the agent to read the listed file. Other
agents can read the common skill directly. A request to run the test sends one
benign interaction using the app's existing configuration/provider access;
authoring the skill sends no traffic. It uses available HTTP/file tools and
public APIs/Proxy commands, without starting or reconfiguring services.

The result is a small handoff table with PASS, SKIP, UNVERIFIED or FAIL and
redacted evidence under `.local/e2e/<run-id>/`. Missing capabilities are skipped:
without an eligible enforcing CE, enforcement is skipped; a fail-closed Proxy
can also make the dependent action unavailable. The test never bypasses it.
Overall PASS means the main path was demonstrated, PARTIAL means an action ran
with gaps, FAIL means an observed integration failure, and NOT RUN means no safe
real action was sent. Health flags and old traces cannot grant a pass. Policy
denials and application answer quality are reported separately from handoff
proof. Optional detective observations require no extra action or analytics wait.

## Agent-guided MAS offboarding

The [MAS offboarding skill](skills/mas-offboard/SKILL.md) retires the selected
MAS runtime and soft-deletes its CF registration through public APIs. It keeps
audits, telemetry, images, volumes and Proxy recovery state. After
verified offboarding, its private app folder keeps only `offboarding.json` and
the existing `.env`; all other app files and subdirectories are removed. Soft
deletion retires active registration/configuration; the
retained evidence is not a configuration backup or a restore workflow. Platform
services and CE registrations remain.

Use the [MAS runner prerequisites](#independent-mas-runner) and the agent setup
described under [onboarding](#agent-guided-mas-onboarding). Start the agent from
`testbed/` and supply the intended Management endpoint/workspace plus a MAS UUID,
instance or bundle path. For example, ask it to offboard `private/mas/support-one`
while retaining history. Ambiguous targets are resolved in plain chat before
mutation; an unambiguous offboarding request authorizes its scoped stop/delete.

| Agent | Wrapper | Invocation |
| --- | --- | --- |
| Codex | `.agents/skills/mas-offboard/SKILL.md` | `$mas-offboard` followed by the target |
| Claude Code | `.claude/skills/mas-offboard/SKILL.md` | `/mas-offboard` followed by the target |

If the wrapper is not discovered, explicitly ask the agent to read the listed
file. Other coding agents can read the common skill directly. The skill identifies
instances sharing the exact MAS, retires only the authorized runtime scope through
`mas:down`, then uses Management's documented DELETE with `_purge=false` and
verifies removal and applicable CFN synchronization. Failed/uncertain operations
retain progress and stop; a DELETE response alone is not full verification.

An owner-private `offboarding.json` records progress beside the bundle's receipt.
The shared [record contract](skills/mas-offboard/references/offboarding-record.md)
defines completion and resume behavior. All recovery inputs stay in place until
offboarding is verified. Then the skill consolidates necessary nonsecret history
into `offboarding.json` and removes the remaining private app files, including
`receipt.json`, Compose/assets, declarations and `.env.example`. The existing
`.env` stays unchanged; a missing one is not recreated. Shared directories,
other apps, `.local/mas/`, images, volumes and Proxy-owned resources are outside
this app-file cleanup. Partial cleanup is recorded and resumed without another
Management DELETE. A reduced folder is no longer launchable; its receipt records
the outcome. Old runner status/down commands require the deleted recipe;
use the receipt and saved public Proxy CLI for any further scoped inspection.

Onboard the same app again through `mas-onboard`: active duplicate checks remain.
If Management absence is verified but an offboarding stage remains incomplete,
the agent reports recovery separately and can prepare an isolated fresh onboarding;
it does not mark the old operation complete. The new registration gets new
MAS/MCP IDs and an unused bundle, runner instance/project and Proxy scope. Use a
fresh display name when exact reuse was not requested; the API does not guarantee
that soft-deleted names become available. An explicitly requested reserved name
is reported as a conflict, never freed through a hard purge or hidden rename.

Offboarding invocation changes the selected runtime/registration; creating or
editing the skill does not perform those actions. Broader platform/Proxy storage
cleanup requires a separate supported workflow.

## Live terminal status

Run `task status:watch` in a terminal for the same platform selection in a
refreshing table. It shows the `cf`, `scope`, `ces`, `infra` and `initialization`
groups, with status, uptime, restart count, last-seen age and the existing URLs.
Section titles have full-width dashed dividers, with a space after the title
(for example `CF ---` and `CEs ---`) and a blank line before each section.
The header counts ready selected managed units; excluded/deferred and
registered-only rows are informational. MAS and Proxy instances use their
[separate status command](#independent-mas-runner).

```sh
task status:watch
# Integer seconds, minimum 1; the default is 2.
task status:watch IOC_TESTBED__WATCH_INTERVAL=5
```

Press `q` or Ctrl+C to quit. The command restores the terminal and returns zero
on quit even when units are unready. Explicit process signals allow up to 15 seconds
for the owned nested process group to stop; API checks are cancelled rather than waiting for
their normal deadline. Redirected output is rejected; use plain
`task status` for scripts. Existing `IOC_TESTBED__NO_COLOR` and
`IOC_TESTBED__FORCE_COLOR` controls apply. No history or runtime state is written.

CE rows combine container and Management status. Managed CE last-seen ages come
only from the matching enabled CE's Management heartbeat; unknown heartbeats show
`–`. If registration cannot apply because a required component is excluded,
container readiness still applies and the registration suffix is neutral.
Registered-only rows use their known testbed unit ID, such as `ce.demo`, while
retaining `(registered only)`; external or ambiguous registrations use their
registered names. Their last-seen ages come from their own registration record,
including disabled versions.
Other running containers use their newest successful Docker health probe, or
dimmed `now` when they have no healthcheck. Stopped containers and jobs use their
finished time. Last-seen ages turn yellow after three healthcheck intervals
(30 seconds per interval when unspecified), red for unready units, and grey
for finished initialization jobs and registered-only CEs.

Registration refreshes independently, at most once every ten seconds; its
header shows the age of the last completed check. A failed check is shown
explicitly, retaining stale registered-only inventory without claiming it is
currently Online. The last five observed status changes are kept in memory;
a changed row is bold for one refresh. The initial observation is the baseline.

On narrow terminals the table drops restart count, uptime, then last-seen age,
keeping status and URL. Long retained values wrap; unit names shorten last.
Resize redraws the table. Use a sufficiently tall window to see every row;
there is no scrolling or interactive service control.

## Optional RADAR detection

Complete the setup above first. Template remains the default CASA enforcement CE.
RADAR registers as `DETECTIVE`: SCOPE session callbacks trigger its investigation,
and it reads session data and writes findings through the CF-specific SCOPE API.
CFN `GetDisposition` selects CASA engines, so RADAR's detector findings do not
block a request through that flow. Its gRPC Evaluate response is a fixed upstream
stub, not a detector verdict. Selecting only `radar` is detection-only; keep
`template,radar` for enforcement and detection together.

Uncomment and configure the RADAR model/key entries in `.env.example` when copying
it, or add them to your existing testbed `.env`:

```dotenv
IOC_TESTBED__CES=template,radar
IOC_TESTBED__CE_RADAR_LLM_MODEL_NAME=<generation-model>
IOC_TESTBED__CE_RADAR_LLM_GATEWAY_API_KEY=<provider-key>
# Optional; empty selects https://api.openai.com/v1.
IOC_TESTBED__CE_RADAR_LLM_GATEWAY_BASE_URL=https://<provider-host>/v1
```

These are independent of SCOPE's model settings; the same provider values may be
set explicitly. No root or unprefixed provider variables are inherited. A local
unauthenticated provider may use `unused` as its nonempty API key. Model/key are
required only when `ce.radar` is managed. Backend and UI pins/overrides are
`IOC_TESTBED__CE_RADAR_TAG`/`IOC_TESTBED__CE_RADAR_IMAGE` and
`IOC_TESTBED__CE_RADAR_UI_TAG`/`IOC_TESTBED__CE_RADAR_UI_IMAGE`.
The [pinned integration sources](compose/ces/radar/UPSTREAM.md) describe their
separate versions and native interfaces.

```sh
task check
task up
task status
```

When using selectors on the command line instead, repeat them on each command.
Status checks both managed registrations by their configured names and displays
the RADAR API/UI URLs using their published ports. The backend image's `/health`
probe and the UI's HTTP probe establish liveness, not successful detection or
browser API access. RADAR can report an unknown SCOPE state until it checks a
session. Its registration retries are upstream defaults: an initial attempt,
then up to ten retries at thirty-second intervals. Useful detection requires a
real CFN-issued identity; the testbed does not configure a fallback CE ID.

The default editable `compose/scope/event-exporter/config.yaml` remains the base
configuration. The renderer preserves its fields/rules and adds this rule when
RADAR is selected, deduplicating an identical filter/destination pair:

```yaml
rules:
- rule: 'type startsWith "topology.session."'
  callback_url: http://ioc-testbed-ce-radar:9100/callback
```

An inline Compose config with a content-derived name makes `task up` recreate the
exporter when the resulting rules change. No generated rule file is written into
the folder. Deselecting RADAR removes the generated rule, preserving rules you
authored in the base file. An empty `IOC_TESTBED__SCOPE_EVENT_EXPORTER_CONFIG_FILE`
uses that base. A nonempty override names a contained custom file, mounted unchanged;
add the RADAR rule there yourself. After editing a custom file, restart only the
project exporter so it rereads the file:

```sh
exporter_id=$(docker ps -q --filter label=com.docker.compose.project=ioc-testbed --filter label=com.docker.compose.service=event-exporter)
docker restart "$exporter_id"
```

The rule sends **all** session lifecycle events seen by this SCOPE exporter to
RADAR, independently of CF MAS associations, and can cause model calls for those
sessions. Checks and health do not invoke the model. RADAR keeps session tracking
in memory; enabling or restarting it does not automatically replay old sessions.
Send fresh supported Observe telemetry through the collector to exercise detection.
Inspect RADAR logs and its `ioc.ce.radar.output` Cognition Store entries through
SCOPE APIs; a first output need not have an entry in `.history`.

The UI container is exposed on <http://localhost:9101> by default. Its browser
calls SCOPE's integration API (default `http://localhost:8081`) and Management
(default `http://localhost:9000/api`) directly. Management's browser override
`IOC_TESTBED__CF_UI_BROWSER_API_URL` is inherited with `/api` appended; trailing
slashes are normalized. Override the RADAR UI destinations independently with
`IOC_TESTBED__CE_RADAR_UI_SCOPE_API_URL` and `IOC_TESTBED__CE_RADAR_UI_MGMT_API_URL`.
No credentials are embedded in the UI. A protected Management API unsupported by
the published UI cannot be used by adding browser secrets or disabling API auth.
RADAR callback and browser API URL overrides must be HTTP(S), without embedded
credentials, query strings or fragments.
Browser access also requires API CORS permission for the UI origin; SCOPE API
browser compatibility must be verified on the configured installation before
claiming a working dashboard. HTTP readiness alone does not establish this.

UI 0.1.0 expects one registered CE with the configured name and at most one MAS
associated with it. With zero associations its application list is empty; multiple
associations are unsupported. For an existing MAS, use Management's public
`GET /api/cognition-engines` to find the RADAR CE ID, then
`POST /api/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/cognition-engines`
with `{"ce_id":"<radar-ce-id>"}`. This adds the association without replacing
other CE assignments. Inspect the resulting association and fresh outputs before
opening the dashboard; the testbed does not create a MAS or change associations.

`IOC_TESTBED__EXCLUDE=ce.radar` leaves the UI and callback configured for an external
detector replacement. Use `IOC_TESTBED__CE_RADAR_HOST` for its advertised reachable
host, and `IOC_TESTBED__CE_RADAR_CALLBACK_URL` if the exporter needs a separate
HTTP(S) callback destination. The fixed detector listen ports are 9100/50052;
host-run replacements and CFN must agree on reachable addresses and ports.
Excluding only `ce.radar-ui` retains the detector. Both exclusions mean external
replacement: without a supported external probe, health shows `Not probed` and
remains incomplete, while status shows informational `Excluded`. Deselect `radar`
to omit both units and the generated callback instead.

## Telemetry and analytics

Point applications instrumented with the Observe SDK at the published OTLP
endpoints, `http://localhost:4318` (HTTP) or `localhost:4317` (gRPC). The
[pinned SCOPE deployment tutorial](https://github.com/ioc-project/scope/blob/a5eea6b274228c5be51af0c2f94c16d9293608ac/docs/tutorials/deploy-scope.md)
describes the supported telemetry format and API usage. Deploying a sample MAS
is separate from starting this stack.

The collector writes traces/logs/metrics into ClickHouse and also forwards logs
to the CF event exporter. The session-end trigger polls completed sessions and
feeds normalization, then embedding/evaluation/semantic/cognitive-failure/protocol
analysis through RabbitMQ. On its first start the trigger begins with new sessions;
it retains a delivery ledger across restarts. Late and out-of-order completed
sessions are found by their session ID and end timestamp, rather than a source-clock
watermark. Notifications are persistent RabbitMQ messages; a delivery marker is
stored only after the broker reports routing success. A failure between publishing
and recording can cause redelivery. The ledger grows with completed sessions, and
the polling query scans session keys; this deployment targets local testbed scale.

Container readiness verifies the selected daemons and initialization job, not the
success of every analysis. Inspect `task logs IOC_TESTBED__UNIT=scope.ingestion`
and the other worker unit logs, then use SCOPE's documented public APIs to inspect
results. Periodic grouping/intelligence jobs also require their configured session
counts and intervals. An empty dashboard before sending supported telemetry is
expected.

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
| `scope.gateway` | 8083 → 8080 | `IOC_TESTBED__SCOPE_UI_PORT` |
| `scope.event-exporter` | 4417 gRPC | `IOC_TESTBED__SCOPE_EVENT_EXPORTER_GRPC_PORT` |
| `infra.rabbitmq` | 5672 AMQP, 15672 management | `IOC_TESTBED__SCOPE_RABBITMQ_AMQP_PORT`, `IOC_TESTBED__SCOPE_RABBITMQ_MANAGEMENT_PORT` |
| `infra.neo4j` | 7474 HTTP, 7687 Bolt | `IOC_TESTBED__SCOPE_NEO4J_HTTP_PORT`, `IOC_TESTBED__SCOPE_NEO4J_BOLT_PORT` |
| `infra.clickhouse` | 8123 HTTP, 9009 → 9000 native | `IOC_TESTBED__SCOPE_CLICKHOUSE_HTTP_PORT`, `IOC_TESTBED__SCOPE_CLICKHOUSE_NATIVE_PORT` |
| `infra.otel` | 4317 gRPC, 4318 HTTP | `IOC_TESTBED__OTEL_COLLECTOR_GRPC_PORT`, `IOC_TESTBED__OTEL_COLLECTOR_HTTP_PORT` |
| `ce.template` | 50051 gRPC, 8080 notifications, 8082 health | `IOC_TESTBED__CE_TEMPLATE_GRPC_PORT`, `IOC_TESTBED__CE_TEMPLATE_NOTIFICATION_PORT`, `IOC_TESTBED__CE_TEMPLATE_HEALTH_PORT` |
| `ce.demo` | 18001 gRPC, 18000 HTTP | `IOC_TESTBED__CE_DEMO_GRPC_PORT`, `IOC_TESTBED__CE_DEMO_HTTP_PORT` |
| `ce.radar` | 9100 HTTP, 50052 gRPC | `IOC_TESTBED__CE_RADAR_HTTP_PORT`, `IOC_TESTBED__CE_RADAR_GRPC_PORT` |
| `ce.radar-ui` | 9101 → 8080 | `IOC_TESTBED__CE_RADAR_UI_PORT` |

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
| `IOC_TESTBED__SCOPE_API_URL` | `http://ioc-testbed-scope-api:8000`, CEs using the CF integration API |
| `IOC_TESTBED__SCALE_DB_PASSWORD` | Required shared IoC database password; mapped to `POSTGRES_PASSWORD` in the database, CF and SCOPE containers |
| `IOC_TESTBED__SCOPE_RABBITMQ_PASSWORD` | Required SCOPE broker and RabbitMQ client password |
| `IOC_TESTBED__SCOPE_CLICKHOUSE_PASSWORD` | Required SCOPE ClickHouse store and telemetry client password |
| `IOC_TESTBED__SCOPE_NEO4J_PASSWORD` | Required SCOPE Neo4j graph-store password |
| `IOC_TESTBED__CF_MGMT_ADMIN_USER_PASSWORD` | Required CF Management `admin` login password |
| `IOC_TESTBED__CF_UI_NEXTAUTH_SECRET` | Required CF UI authentication/session secret |
| `IOC_TESTBED__SCALE_DB_HOST`, `IOC_TESTBED__SCALE_DB_INTERNAL_PORT` | `ioc-testbed-db`, `5432`, application clients and ensure job |
| `IOC_TESTBED__SCALE_DB_USER`, `IOC_TESTBED__SCALE_DB_BOOTSTRAP_DB` | `testbed`, `testbed`, database bootstrap identity/root database |
| `IOC_TESTBED__CF_MGMT_DB_NAME`, `IOC_TESTBED__SCOPE_API_DB_NAME`, `IOC_TESTBED__CFN_AUDIT_DB_NAME` | `cfn_mgmt`, `cognition_store`, `cfn_audit`; one shared bootstrap list |
| `IOC_TESTBED__SCOPE_RABBITMQ_HOST`, `IOC_TESTBED__SCOPE_RABBITMQ_INTERNAL_AMQP_PORT`, `IOC_TESTBED__SCOPE_RABBITMQ_INTERNAL_MANAGEMENT_PORT` | `ioc-testbed-rabbitmq`, `5672`, `15672`, workers and session trigger |
| `IOC_TESTBED__SCOPE_RABBITMQ_USER` | `testbed`, broker and clients |
| `IOC_TESTBED__SCOPE_CLICKHOUSE_HOST`, `IOC_TESTBED__SCOPE_CLICKHOUSE_INTERNAL_HTTP_PORT`, `IOC_TESTBED__SCOPE_CLICKHOUSE_INTERNAL_NATIVE_PORT` | `ioc-testbed-clickhouse`, `8123`, `9000`, clients and initialization |
| `IOC_TESTBED__SCOPE_CLICKHOUSE_NATIVE_ENDPOINT` | `tcp://ioc-testbed-clickhouse:9000`, collector; change alongside host/port when replacing the store |
| `IOC_TESTBED__SCOPE_CLICKHOUSE_USER`, `IOC_TESTBED__SCOPE_CLICKHOUSE_DATABASE` | `testbed`, `default`, clients/collector/initialization |
| `IOC_TESTBED__SCOPE_NEO4J_HOST`, `IOC_TESTBED__SCOPE_NEO4J_INTERNAL_BOLT_PORT`, `IOC_TESTBED__SCOPE_NEO4J_DATABASE` | `ioc-testbed-neo4j`, `7687`, `neo4j`, API/worker; username is `neo4j` |
| `IOC_TESTBED__SCOPE_NEO4J_URI` | `bolt://ioc-testbed-neo4j:7687`, worker; change alongside host/port |
| `IOC_TESTBED__SCOPE_EVENT_EXPORTER_ENDPOINT` | `http://ioc-testbed-event-exporter:4417`, collector |
| `IOC_TESTBED__SCOPE_EVENT_EXPORTER_CONFIG_FILE` | Unset/empty: editable base `./compose/scope/event-exporter/config.yaml`, rendered inline with the generated RADAR rule when selected. Nonempty: contained custom file mounted unchanged; add the RADAR rule yourself. See [RADAR detection](#optional-radar-detection). |
| `IOC_TESTBED__CE_TEMPLATE_HOST`, `IOC_TESTBED__CE_TEMPLATE_NAME`, `IOC_TESTBED__CE_TEMPLATE_DECISION` | `ioc-testbed-ce-template`, `template-ce`, `allow`; advertised host for all Template interfaces |
| `IOC_TESTBED__CE_DEMO_GRPC_ADDRESS`, `IOC_TESTBED__CE_DEMO_HEALTH_URL`, `IOC_TESTBED__CE_DEMO_NOTIFICATION_URL` | `ioc-testbed-ce-demo:18001`, `http://ioc-testbed-ce-demo:18000`, same HTTP base; advertised addresses |
| `IOC_TESTBED__CE_DEMO_NAME`, `IOC_TESTBED__CE_DEMO_CONFIG_FILE` | `demo-ce`, included example policy path |
| `IOC_TESTBED__CE_RADAR_NAME`, `IOC_TESTBED__CE_RADAR_HOST` | `ioc-radar`, `ioc-testbed-ce-radar`; native registration identity/host |
| `IOC_TESTBED__CE_RADAR_CALLBACK_URL` | Derived `http://<RADAR advertised host>:9100/callback`; exporter destination override |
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
