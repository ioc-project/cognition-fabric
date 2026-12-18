<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# Private MAS app bundle

All paths here are relative to the testbed root. Use the current
`README.md`, section "Independent MAS runner", for launch/configuration and
prerequisites. Generate each bundle from the selected app's verified source,
image and documentation using the schemas and Proxy scaffold below. Agent/tool
identities, settings, topology and application commands belong to that app.

```text
private/mas/support-one/
  mas.json
  compose.yaml
  versions.yaml
  .env.example
  .env
  onboarding.json
  identities.json
  receipt.json
  README.md
  ...application configuration assets
```

`receipt.json` exists after a confirmed create or explicit reuse; unresolved IDs
in a draft must remain clearly marked and never be presented as launchable.
The included `.gitignore` excludes the entire `private/` tree. In a Git worktree,
check that the effective ignore still applies with `git check-ignore` before
storing credentials. A copied standalone testbed need not have Git installed or
be a repository: verify the included `private/` ignore rule and private permissions
instead, without running `git init`. Recheck effective ignores if it is later
placed in a Git worktree. Use mode 0700 directories,
0600 secret files and safe contained writes; reject paths/symlinks escaping the
testbed or aliasing another instance. No external bind sources or parent-relative
paths are needed. Do not change platform configuration, root tasks or shared
platform files. Keep source evidence and any copied assets in this bundle, preserving
upstream license notices. New testbed-authored YAML/scripts use the copyright and
SPDX header used by the testbed source; JSON has no comment header:

```text
# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0
```

Source inspection does not authorize a new image build.

## App descriptor and identity

Write a version-1 `mas.json` with app-relative file names:

```json
{
  "version": 1,
  "compose_file": "compose.yaml",
  "versions_file": "versions.yaml",
  "identity_file": "identities.json",
  "prepare_services": ["api"],
  "readiness": {"service": "api", "port": 8080, "path": "/ready"}
}
```

These service/port/path values are illustrative; replace them with verified app
values. `prepare_services` are prerequisite helpers only. The Proxy controller
starts mapped agent/MCP workloads; helpers and their transitive dependencies must
not start those workloads first. Use optional `cfn_url`, `management_url`,
`scope_url`, `application_id`, `trusted_ingress_peers`, `platform_variables` and
`proxy_environment` only as documented by the runner. Configure host-facing
Management/CFN/SCOPE URLs separately from the adapter's container-reachable CFN
gRPC address (`CF_ENFORCEMENT_ADDRESS`). Defaults only apply to the standard stack.

The runner instance uses 1–48 lowercase letters, digits or hyphens, starting with
a letter. Its Compose project is `ioc-testbed-mas-<instance>`; every identity
workload reference must name that exact project and a real Compose service:

```json
{
  "workspace": "default",
  "mas_id": "<returned-mas-uuid>",
  "workloads": [
    {"workload_ref": "compose:ioc-testbed-mas-support-one/service:assistant", "kind": "agent", "agent_id": "assistant"},
    {"workload_ref": "compose:ioc-testbed-mas-support-one/service:tools", "kind": "mcp_server", "mcp_server_id": "<returned-mcp-uuid>"}
  ],
  "external_destinations": [{"setting": "OPENAI_BASE_URL", "agent_id": "model-provider"}]
}
```

Set `workspace` to the canonical workspace value required by the deployed Proxy
identity contract; `default` is the standard example, not a value inferred from
an arbitrary display name. Read the current public identity example linked by
the runner guide when using another workspace. Include an MCP mapping only when
that server exists and its workload is enrolled. External provider identifiers
are separate from registered agents. The `setting` is the app's actual supported
URL variable, not a fabricated universal variable. Several MCP mappings are
supported; do not manufacture one for an app that uses none.

One Compose workload reference has one canonical agent or MCP identity in this
runner. Multiple agents in one process require an upstream-supported integration
or an app-supported way to launch separate workloads. Do not split an image into
invented roles or assign a single process several conflicting identities.

## Images, native settings and recipe

Use the app `versions.yaml` `images` schema: each entry has `repository`,
`tag`, `tag_variable` and `image_variable`. Select an actual published version
supporting the Docker daemon architecture by default. An explicitly requested
local app image follows the rules below. No `latest`, `main` or `dev` for either
source. Full image reference overrides take precedence over tag overrides.
Keep the shared Proxy defaults/pins in testbed `versions.yaml`; do not vendor
Proxy implementation or generate another image-control mechanism.

### Local images and authorized builds

When the user explicitly requests a local build or supplies a local image to use,
opt in separately for each app-owned image with `source: local` and
`image_id: sha256:<64 lowercase hex digits>` in the app's `versions.yaml`.
Use exactly the `Id` returned by `docker image inspect` on the runner's Docker
daemon/context. Do not infer it from another digest field. Missing `source` or
`source: published` keeps registry acquisition; published entries must omit
`image_id`. Shared Proxy/platform images stay published. Preserve local source/ID
requirements under image/tag overrides and reject conflicting pins or sources
for the same resolved reference. Local-image services may omit `pull_policy`
or use `missing`/`never`, never a refreshing/build policy.

A local-build request authorizes a reviewed `docker build` or
`docker buildx build --load` using the documented Dockerfile, target/context,
an explicit native Linux `--platform` and a versioned tag. Show the exact command
in commentary before executing it; do not ask for the same authorization again.
If Buildx is used, explain its prerequisite and `--load` as in
`README.md`, section "Local app images".
Review the Dockerfile, build context and `.dockerignore` so broad `COPY`
instructions cannot include real dotenv, private bundles or credentials.
Do not run host setup scripts, Make/build wrappers, forward `--ssh` or host
credentials without an explicit request for that additional action. Explain
such a prerequisite instead of silently running it. Dockerfile `RUN` steps
belong inside the intended Docker build. Source modification still needs its
own scope; missing Dockerfile/target/instrumentation evidence is a blocker,
not permission to invent a working build.

Only explicitly supplied build-only secrets may be passed with BuildKit
`--secret`; never use secret-bearing build arguments, copy real dotenv/key files
into layers or implicitly forward ambient credentials. A runtime LLM key does
not imply a build secret is needed. Record source repository/location, revision
(and dirty state when relevant), Dockerfile/target, exact build command, native
platform, image reference and inspected ID in the private bundle README. Record
only secret IDs/file placeholders in that command/provenance, never values.

Build/load before launch, outside the runner; application source is not a runtime
bundle dependency. The runner checks presence, ID and native OS/architecture
before preflight and again at acquisition instead of pulling. Inspect again
after a rebuild, daemon/context or image-store change and explicitly update the
pin when the reported ID differs. Keep unresolved builds/compatibility pending;
never build as an automatic fallback for a missing publication. See the runner
guide for complete build/inspect and unchanged launch commands.

### Native settings

Use only necessary native settings in the app dotenv and explicit Compose
`environment` mappings. Optional empty credentials should be omitted/commented,
not emitted as empty secret variables. The runner precedence is defaults,
selected app dotenv, then explicit `--set`; ambient application exports are not
an implicit input. Its literal dotenv reader does not interpolate shell variables
or execute commands. Use it when reading the selected file; never `source`/`eval`
dotenv or a rendered Compose environment. Do not put secret values in `--set`
examples or shell history. Keep real keys only in the private `.env`.

## Public Proxy integration services

The runner renders the app recipe with profile `envoy`. When generating Compose,
read the [generic Proxy scaffold](proxy-compose.md). Preserve/adapt its public inputs:
`envoy`, `sidecar-installer` and `traceparent-wasm-installer` in that profile.
The public CLI owns their activation; they are not app `prepare_services`.
Keep the network anchor pattern with an `envoy` alias on every mediated agent
network. For an enrolled MCP server, use the scaffold's namespace anchor and
`mcp-ingress-guard` dependency pattern, with the MCP workload joining the anchor's
network namespace. The anchor/guard are helpers; the controller owns
the MCP workload. An app with no MCP server does not need a fabricated MCP mapping
or MCP-specific guard dependency. Adapt helpers and networks to the real app
while preserving the published Proxy guide's isolation and trust requirements.

Recipes reference launcher-supplied `${ENVOY_IMAGE}`, `${SIDECAR_IMAGE}`,
`${TRACEPARENT_WASM_IMAGE}` and, where used, `${MCP_GUARD_IMAGE}`, with
`${ENFORCEMENT_PLATFORM}` for Proxy helper platforms. `OPERATOR_DOCKER_IMAGE` is
also launcher-supplied for the public CLI; do not add a separate controller
service. These are reserved runtime controls: never define them in the app
dotenv or `.env.example`. The launcher resolves them from shared pins and the
documented optional Proxy image selectors. Preserve this prebuilt-image
input shape rather than copying Proxy implementation or build entries.

Read the runner's linked, versioned Proxy onboarding guide before declaring
compatibility. Docker Envoy needs Linux tools, private PID namespaces and
effective healthchecks; HTTP clients must consume generated TLS trust/client
certificate settings. Routes come from supported native `A2A_HTTP_URLS`,
`MCP_SERVER_URL`, `AI_GATEWAY_BASE_URL`/`OPENAI_BASE_URL` settings. Different app
variable names can be mapped to these Compose environment keys only if the
application actually consumes the Proxy-rewritten values. An alias alone cannot
adapt an incompatible client. Preserve activity metadata and application evidence
required by A2A, MCP and model routes. An open port proves none of those obligations.

Keep enrolled agents on private mediated networks. Join shared `ioc-testbed`
only through appropriate app helpers, such as a telemetry relay/network anchor.
Choose loopback host ports and nonoverlapping networks for this instance without
changing Docker's global pools or other projects. The readiness target must be an
HTTP path on exactly one published container port. The recipe rejects `build`,
`include`, `extends`, source `env_file`, fixed `container_name`, outside bind
sources, host/foreign network namespaces, inherited filesystems and custom/bind
volume drivers. Copy required configuration assets into the private bundle;
publish no prerequisite that reads CF source or another checkout.

Preserve telemetry identity separately from CF's canonical MAS UUID. Set
`application_id` to the app's actual emitted value when known and configure its
OTLP destination for the running SCOPE stack. If multiple deployments emit a
hardcoded shared ID, report that limitation rather than promising per-instance
SCOPE/RADAR isolation.

## Bundle validation and final command

Check the descriptor, versions, onboarding and identity JSON/YAML for syntax and
the documented constraints. Render Compose privately using the app-selected
literal environment and resolved pins; capture its output rather than displaying
secrets. Check image references, file/volume sources, explicit environments,
helpers versus controlled workloads, port bindings, networks and readiness.
Do not install or call private Proxy modules to obtain a static pass. If a render
or public compatibility check was not run, state that explicitly.

Verify the saved MAS through Management and the public CFN metadata read; every
agent/MCP mapping must resolve to those returned identities. Keep the receipt and
bundle on partial failure so the next attempt can resume without creating a MAS.
Once prepared, print:

```sh
task run:full-mas -- --app private/mas/support-one --instance support-one
```

That command loads this bundle's `.env`, performs the runner's public Proxy
preflight and starts only this MAS instance. It stays in the foreground; Ctrl+C
retires its Proxy before stopping the app. A request to generate/onboard does
not automatically run it. After a requested launch, the existing independent
inspection/retirement commands are:

```sh
task mas:status -- --instance support-one
task proxy:logs -- --instance support-one
task mas:down -- --instance support-one
```

The generated README records source/image evidence, required settings by name,
known versus inferred metadata, exact endpoints, instance/project, launch and
inspection commands, validation actually performed and unresolved limitations.
Do not equate public preflight, Active state or readiness with verified enforcement,
audit delivery or SCOPE/RADAR processing.
