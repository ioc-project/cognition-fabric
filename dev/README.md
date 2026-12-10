# Run Cognition Fabric locally

Run these commands from the `cognition-fabric` repository root. The local tasks
run CF components from this checkout and use [deploy/](../deploy/README.md) to
start Postgres and SCOPE infrastructure. The bundled NOA A2A app and Enforcement
Proxy start together after MAS onboarding.

## Fresh checkout

Clone the repository, then work from its root:

```bash
git clone https://github.com/ioc-project/cognition-fabric.git
cd cognition-fabric
```

Install dependencies and create `.env` as described below. First startup
initializes the local databases and registers the CF services.

## Layout and prerequisites

| Directory | Purpose |
|---|---|
| `api/` | Shared Go module, canonical protobufs and API contracts |
| `cfn/` | CFN Go service |
| `cf-mgmt/` | Python Management service |
| `cf-ui/` | Next.js Management UI |
| `samples/demo-ce/` | Go policy-driven CE |
| `samples/template-ce/` | Python CE with MAS notifications |
| `samples/noa-trip-planner-a2a/` | Bundled NOA A2A sample and MAS declaration |
| `dev/` | Launcher, Compose overrides, helper tools and regression tests |
| `deploy/` | Shared Compose stack, enforcement overlays and database image source |

Use a Bash-capable macOS or Linux environment; on Windows, use WSL with Docker
integration. Docker Engine on Linux needs
[QEMU/binfmt emulation](https://docs.docker.com/build/building/multi-platform/#qemu)
for images whose selected platform differs from the host architecture. Docker
Desktop includes emulation. Install the following host tools for the full source
workflow:

| Tool | Requirement and use |
|---|---|
| [Git](https://git-scm.com/downloads), Bash and standard Unix utilities | Clone the checkout and run the launchers. |
| curl and OpenSSL | Check HTTP readiness and generate the UI authentication secret. |
| [Docker with Compose](https://docs.docker.com/compose/install/) | Compose v2.24.4+ and a running Docker daemon for infrastructure, images and process integration tests. |
| [Go Task](https://taskfile.dev/docs/installation) | Task v3 (`task --version`); use the upstream installation instructions for your platform. |
| [Go](https://go.dev/doc/install) | Go 1.25.9+ with its matching `gofmt` on PATH, as required by `go.work`. |
| [Python](https://www.python.org/downloads/) | `python3` on PATH for dependency-free port checks and API generation helpers; system Python is independent of uv-managed application environments. |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | For Management, CFN documentation helpers, locked Template CE and NOA environments, and API validators; CI uses 0.13.7. |
| [Node.js and npm](https://nodejs.org/en/download) | Node 20 is the default in [`cf-ui/.nvmrc`](../cf-ui/.nvmrc), at least 20.9, with its compatible npm. |

Select an installed Go 1.25.9+ on PATH; `GOTOOLCHAIN=local go version` checks
that installation without automatic toolchain selection. The Go modules use the
shared API module through `go.work` and relative module replacements.

`task test` and `task check` run the Demo CE's Go race tests. On Linux, install a
C compiler such as GCC with the system development headers, and enable CGO
(`go env CGO_ENABLED` should print `1`). See the
[Go race detector requirements](https://go.dev/doc/articles/race_detector#Requirements).

If a selected GHCR image is private, authenticate Docker before starting it. The NOA
proxy launcher also downloads reviewed upstream runtime files into ignored local
cache. If that source repository requires authentication, install GitHub CLI
(`gh`) and authenticate with read access; no separate proxy checkout is needed.
Native NOA tasks use uv to select an installed Python 3.11+ for the upstream
launcher. They do not download Python; macOS's system Python 3.9 is insufficient.

Install uv from its [public installation guide](https://docs.astral.sh/uv/getting-started/installation/).
For the tested version on macOS/Linux:

```bash
curl -LsSf https://astral.sh/uv/0.13.7/install.sh | sh
```

Follow the installer's PATH instructions and check `uv --version`. Management's
component-local `.python-version` and CFN's documentation helper select Python
3.11.x through uv; uv provisions it without changing system Python. Management
supports Python 3.11+ (below 4); the default does not pin a patch release. Samples
keep their existing Python settings.

For Management alone using public PostgreSQL, follow the
[standalone setup](../cf-mgmt/README.md#standalone-management-with-public-postgresql).
It does not require SCOPE images, a root `.env`, or gateway credentials.

Policy-management builds add migration `policy_management_0012` after
`mas_application_id_0011`. Normal Management source startup applies it through
the existing migration preflight. Use the same build lineage when switching
source/images; never stamp or reset a database to bypass an older build's
unknown-revision check. The [policy REST guide](../api/mgmt/docs/POLICIES.md)
provides seed/API checks. CFN reads fresh policy context for every enforcement
request and sends the selected policies to CEs. Upgrade Management before CFN;
a missing context is an operational error. CEs need the new contract to evaluate
these policies; Template CE logs receipt only. Use the [Policies page and MAS Policies tab](../cf-ui/README.md#policies) to manage definitions and assignments. Run compatible Management and UI source revisions; group onboarding requires the new Management create contract.

Prepare dependencies once, with compatible Python/Node versions selected:

```bash
(cd cf-mgmt && uv sync --locked)
go -C api mod download
go -C cfn mod download
go -C samples/demo-ce mod download
npm --prefix cf-ui ci
(cd samples/template-ce && uv sync --frozen --extra test)
(cd samples/noa-trip-planner-a2a && uv sync --frozen --group dev)
```

These commands install the component test, lint and generation dependencies,
including pytest, Black, Flake8, Alembic, ESLint, Prettier, TypeScript and Python
`grpcio-tools`. The API OpenAPI check provisions its pinned validator through uv.
For documentation-site builds, install the separate
[Pages dependencies](../docs/releases.md#documentation-deployment).

Install the pinned Swag generator for `task cfn:docs`, `task cfn:docs:check`
and the aggregate `task check`:

```bash
GOBIN="$HOME/.local/bin" go install github.com/swaggo/swag/cmd/swag@v1.16.6
export PATH="$HOME/.local/bin:$PATH"
```

Keep this PATH entry in your shell startup file if it is not already configured.
The Swagger check verifies the installed module version; Swag's `--version`
display is older than its `v1.16.6` module version.

Install the pinned proto tools using the
[public tool setup instructions](../api/README.md#install-the-protobuf-tools)
for generation, `task proto:check`, `task api:proto:check` and the aggregate
`task check`. Root `task proto` generates bindings; the drift checks use temporary
output without rewriting tracked files.

## Configuration

The repository has one [`.env.example`](../.env.example), with commented sections
for shared infrastructure and each component. Copy it to root `.env`, then
configure the gateway URLs, model aliases and credentials. Root tasks load this
file and supply component-specific connection settings. Do not add a
`cf-mgmt/.env`: Management loads that file with override enabled, so the launcher
rejects it to protect the selected database.

```bash
cp .env.example .env
```

Supply your own gateway/model credentials and `NEXTAUTH_SECRET`. Set
`ENFORCEMENT_PLATFORM` for your host (`linux/arm64` or `linux/amd64`). SCOPE
infrastructure defaults to `linux/arm64`; on an Intel/AMD host, add
`SCOPE_INFRA_PLATFORM=linux/amd64` to root `.env` so those containers run natively.
The SCOPE normalization worker defaults to `linux/amd64`. Optional SCOPE and infrastructure tuning
variables are listed in the root template's "Optional infrastructure overrides"
section. The root template keeps CF settings,
required external configuration and deliberate overrides such as the ClickHouse
database shared with the OTel collector. Root tasks
load `.env` automatically. The monorepo Compose override also uses this file
for SCOPE container environments. The standalone [deployment workflow](../deploy/README.md)
also loads root `.env`. Compose
2.24.4+ is required for replacing the inherited environment-file list with
[`!override`](https://docs.docker.com/reference/compose-file/merge/#replace-value).

The launchers write generated runtime files under gitignored `.local/`.
`CE_CONFIG_FILE` and `CE_MAS_FILE` accept absolute paths or paths relative to the
repository root. To prepare a Go Demo CE policy:

```bash
mkdir -p .local/ce
cp samples/demo-ce/config/config.json .local/ce/config.json
```

For the Go Demo CE, edit the private policy with the MAS ID created during your
own onboarding and its agent/tool identities, then set
`CE_CONFIG_FILE=.local/ce/config.json`. A single-policy configuration can also use
`CE_MAS_FILE` to supply the existing MAS ID. Source and image tasks use the same
private policy. No launcher creates MAS/CE associations for the operator.

Set the NOA identities in root `.env` after
[onboarding the MAS](#noa-onboarding-and-proxy-mode):

```dotenv
NOA_MAS_ID=
NOA_MCP_SERVER_ID=
```

Template CE can start before onboarding and does not need the Go Demo CE policy
file.

## Start infrastructure and services

These are operator commands; each foreground service needs a separate terminal.
The infrastructure task preserves existing volumes and creates the local CF
databases only when absent. It refuses to mix unowned published CF containers
with local database services.

```bash
task infra:up
task run:cfn-mgmt
task run:cfn
task run:cf-ui
task run:template-ce
```

Wait for each service to be ready before starting the next. To use the Go CE,
choose `task run:demo-ce` instead of the Template CE task, after preparing its
policy. Stop the previous CE task before switching; select and enable the desired
CE association in Management. Running another CE does not select it for a MAS.
For notification tests, set `ENABLE_NOTIFICATIONS=true` in the root `.env`.

| Component | Host listener |
|---|---|
| Management | `9000` |
| UI | `9001` |
| CFN HTTP / gRPC | `9002` / `9003` |
| Template CE gRPC / health / notifications | `50051` / `8082` / `8080` |
| Go Demo CE HTTP / gRPC | `18000` / `18001` |
| NOA API | `8125` |
| A2A / MCP / Envoy | Internal to the MAS Compose project |
| SCOPE API / OTel HTTP collector | `8081` / `4318` |

Source listeners and the NOA API default to host loopback. `LOCAL_CF_BIND_HOST=0.0.0.0` is an explicit option
for native Linux mixed source/image operation. Docker Desktop uses
`host.docker.internal`; CE registration advertises an address appropriate to
whether CFN is running from source or an image. The Template task synchronizes
locked runtime dependencies on startup while preserving installed extras.

### Optional: start services with captured logs

Use `tee` to keep output visible in the terminal and save stdout and stderr
under gitignored `.local/logs/`. These commands replace the plain foreground
commands above. Stop an existing instance before starting its logged replacement.
Run each service in a separate terminal and wait for readiness before starting
the next. Mode settings continue to load from the root `.env`.

In each terminal, from the monorepo root, prepare log capture:

```bash
mkdir -p .local/logs
set -o pipefail
```

Then run one service command per terminal:

```bash
task run:cfn-mgmt 2>&1 | tee .local/logs/management.log
```

```bash
task run:cfn 2>&1 | tee .local/logs/cfn.log
```

```bash
task run:cf-ui 2>&1 | tee .local/logs/ui.log
```

```bash
task run:template-ce 2>&1 | tee .local/logs/template-ce.log
```

```bash
task run:full-mas 2>&1 | tee .local/logs/noa.log
```

For the Go Demo CE, replace the Template CE command with:

```bash
task run:demo-ce 2>&1 | tee .local/logs/demo-ce.log
```

`tee` overwrites that service's log on each start; use `tee -a` to append instead.
For integration verification, capture Management, CFN, the selected CE and NOA
logs so health checks, enforcement and MAS notification receipt can be observed.

## Published CF images with the local databases

The existing image tasks pull the selected tag and run only that service through
[`compose/images.yaml`](compose/images.yaml). They share the existing stack
network and retain its service/container names and local ownership labels.
The image file deliberately has no build configuration or infrastructure
dependencies. Image builds use repository-root contexts separately.

```bash
task run:cfn-mgmt:image
task run:cfn:image
task run:cf-ui:image
task run:demo-ce:image
task run:template-ce:image
```

Choose source or image independently for each service, stopping its current
foreground task before switching. Restart the chosen CE task after switching
CFN source/image mode so its registered addresses match reachability. Both
Template CE tasks serve and register health on `8082` because the SCOPE API uses `8081`.
Tags default to `latest` and can be set with `CF_MGMT_SVC_TAG`, `CFN_SVC_TAG`,
`CF_UI_TAG`, `CF_DEMO_CE_TAG`, and `CF_TEMPLATE_CE_TAG`. `LOCAL_CF_MGMT_DB`
selects another compatible local Management database. Shell overrides take
precedence over root Task dotenv.

`CF_REGISTRY` defaults to `ghcr.io/ioc-project` for CF images and the shared DB
started by `infra:up`. The DB tag is `0.2.0`.

## NOA onboarding and proxy mode

The native workflow uses CFN, Management, UI, SCOPE, and the selected CE
from either the local Task workflow or the
[deployment Task](../deploy/README.md#mas-sample-app). NOA and its Proxy
run in a separate Compose project.

1. Set `AI_GATEWAY_BASE_URL`, `AI_GATEWAY_API_KEY` and `NOA_LLM_MODEL` in root
   `.env`. Existing gateway users can explicitly set their current model alias.
   Start CF and a CE through the local tasks or start the base deployment
   with `task deploy:up` and `DEPLOY_ENFORCEMENT` unset or empty. The Task
   starts Template CE by default. Use `DEPLOY_CE=demo task deploy:up` for Demo
   CE. See [custom CE deployment](../deploy/README.md#run-your-own-ce)
   to start CF with your own CE. The [direct script](../deploy/README.md#direct-script-for-advanced-configuration)
   uses Demo CE.
2. In Management UI, create a MAS using **JSON** mode and paste
   [`noa-a2a-mas.json`](../samples/noa-trip-planner-a2a/mas/noa-a2a-mas.json).
   Management attaches auto-associated CEs such as the default Template CE
   on save. For a CE configured for manual association, switch to **Form**
   mode and select it before saving. Verify that the intended CE is enabled
   and online in the workspace assigned to this CFN. See
   [onboarding](../samples/noa-trip-planner-a2a/mas/README.md).
3. Read back that MAS. Set root `NOA_MAS_ID` to its canonical ID and
   `NOA_MCP_SERVER_ID` to `mcp_servers[0].id`. Keep the declaration's agent IDs.
   Custom identities can instead be supplied as upstream canonical JSON through
   `NOA_IDENTITY_FILE`; workload references must use this runtime's project and
   service names.
   NOA's coordinator and agents retain `application_id=noa-trip-planner-mas`;
   the declaration maps this tracing ID to the onboarded MAS. `NOA_MAS_ID` is the
   CF UUID for Proxy enforcement and does not change tracing. See the
   [two tracing identity options](../samples/noa-trip-planner-a2a/mas/README.md#match-the-mas-to-its-telemetry).
4. If you selected Go Demo CE on the deployment stack, follow the
   [deployment policy setup](../deploy/README.md#noa-demo-ce-policy). For Go Demo
   CE started by a local task, copy [the policy example](noa-demo-ce.example.json)
   into `.local/`, replace both ID placeholders, set `CE_CONFIG_FILE` to that
   copy, and restart your Demo CE task. Template CE uses its configured verdict.
5. Wait until CFN exposes the assigned MAS at
   `http://localhost:9002/api/multi-agentic-systems/<MAS_ID>`. Check that its
   enabled, online CE associations select the CE you intend to use, including
   after switching or restarting CEs. Then run:

   ```bash
   task run:full-mas
   ```

The task builds the [bundled NOA A2A application](../samples/noa-trip-planner-a2a/README.md)
and pulls the Proxy images. The controller generates routes, client credentials,
and activation. The task waits for readiness, then follows controller logs.
Ctrl+C retires the MAS and stops its Compose services while preserving state
and volumes.

```text
Client -> NOA API :8125 -> moderator
                            |
                     Envoy -> CFN :9003 -> selected CE
                       |
                       +-- allowed A2A / MCP / LLM requests -> real upstream
```

The controller trusts the API service as the moderator's ingress peer.
Agent networks are internal. The MCP server and Envoy share a guarded namespace; only the guard
initializer receives BPF/NET_ADMIN. Docker Desktop/Linux kernel support is
required. A small OTLP relay forwards telemetry to our existing collector.
The Proxy sends audits directly to CFN.

The Proxy pulls `ioc-sidecar`, `ioc-wasm`, `ioc-operator-docker`, and
`ioc-mcp-ingress-guard` from `PROXY_REGISTRY` (`ghcr.io/ioc-project` by default).
The defaults are immutable multi-platform digests in
[`tools/noa_a2a.py`](tools/noa_a2a.py), reviewed with the launcher at Proxy revision
`59399ccec05b5281faf9127a98254435d3f4a120`. The four image manifests support
`linux/amd64` and `linux/arm64`. `NOA_A2A_PLATFORM` selects the application image
architecture, and `ENFORCEMENT_PLATFORM` selects the Proxy architecture.

A full image reference takes precedence over `NOA_PROXY_*_TAG`, which takes
precedence over the pinned default. Empty overrides retain the pin; `latest`
requires an explicit tag override. A custom `PROXY_REGISTRY` must mirror the
pinned images with the same digests, or provide compatible tag/full-reference
overrides. Update `REVISION` and `IMAGE_DIGESTS` together after testing startup,
a real request and a deny scenario. Do not resolve `latest` dynamically at launch.
These pins cover the Proxy components only, not the entire CF/SCOPE stack.

```bash
task noa:status
task proxy:logs
task noa:down
```

Private installation inputs live in `.local/noa-a2a/`; downloaded upstream files
live in `.local/proxy-runtime/`. Do not edit generated routes, credentials or
activation files. If startup fails, inspect `noa:status` and controller logs,
then use `noa:down` before retrying. Stop NOA with `task noa:down` before stopping
the platform with `task deploy:down`, or the deployment script's `down`
action when using custom settings.
Run `task noa:down` before updating to a checkout with a different pinned
Proxy runtime so the launcher retires its own installation.

## Checks and shutdown

With dependencies installed, configure root [`.env`](#configuration) and run
`task infra:up` before the aggregate tests and checks:

```bash
task test
task check
```

The standalone NOA and development-tool tests can run without infrastructure:

```bash
task test:noa
task test:dev
```

The aggregate covers API, CFN, Management, UI, Go Demo CE, Template CE, NOA and
development/automation tests. Management's existing fixtures recreate tables only
in the dedicated `ioc_test` database; the launcher verifies its connection target
first. `task check` uses nonmutating lint and generation drift checks, then runs
the aggregate. `test:dev` uses Management's Python environment for real Alembic
graph checks; its launchers use command stubs and temporary local listeners,
without starting services or migrating a real database.

`task test:integration` is separate: it starts throwaway Postgres 17 on
`127.0.0.1:55432` and runs CFN process tests with mocked Management/CE peers. CI
uses its supplied isolated database with `INTEGRATION_SKIP_DB=true`.

Stop foreground tasks with Ctrl+C. `task infra:down` stops only owned local CF
images, the native MAS/proxy and infrastructure; it keeps volumes. It refuses to stop
unowned services from the standalone published Deployment workflow.
