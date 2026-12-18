<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# Private MAS app bundle

All paths here are relative to the testbed root. Use the current
`samples/mas/README.md` and `samples/mas/noa-a2a/` as the runner contract and a
working format example. Do not copy NOA identities, credentials, topology or
app-specific settings into another application. Its public Proxy integration
scaffolding is reusable and must be retained/adapted as described below.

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
samples. Keep source evidence and any copied assets in this bundle, preserving
upstream license notices. New testbed-authored YAML/scripts use the copyright and
SPDX header from the included examples; JSON has no comment header. Source
inspection does not authorize a new image build.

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

Follow the NOA `versions.yaml` `images` schema: each entry has `repository`,
`tag`, `tag_variable` and `image_variable`. Select an actual published version
supporting the Docker daemon architecture; no `latest`, `main`, `dev` or local
build. Full image reference overrides take precedence over tag overrides.
Keep the shared Proxy defaults/pins in testbed `versions.yaml`; do not vendor
Proxy implementation or generate another image-control mechanism.

Use only necessary native settings in the app dotenv and explicit Compose
`environment` mappings. Optional empty credentials should be omitted/commented,
not emitted as empty secret variables. The runner precedence is defaults,
selected app dotenv, then explicit `--set`; ambient application exports are not
an implicit input. Its literal dotenv reader does not interpolate shell variables
or execute commands. Use it when reading the selected file; never `source`/`eval`
dotenv or a rendered Compose environment. Do not put secret values in `--set`
examples or shell history. Keep real keys only in the private `.env`.

## Public Proxy integration services

The runner renders the app recipe with profile `envoy`. Preserve/adapt the
generic public inputs demonstrated by `samples/mas/noa-a2a/compose.yaml`:
`envoy`, `sidecar-installer` and `traceparent-wasm-installer` in that profile.
The public CLI owns their activation; they are not app `prepare_services`.
Keep the network anchor pattern with an `envoy` alias on every mediated agent
network. For an enrolled MCP server, retain/adapt the `mcp-network` namespace
anchor and `mcp-ingress-guard` dependency pattern, with the MCP workload joining
the anchor's network namespace. The anchor/guard are helpers; the controller owns
the MCP workload. An app with no MCP server does not need a fabricated MCP mapping
or MCP-specific guard dependency. Adapt helpers and networks to the real app
while preserving the published Proxy guide's isolation and trust requirements.

Recipes reference launcher-supplied `${ENVOY_IMAGE}`, `${SIDECAR_IMAGE}`,
`${TRACEPARENT_WASM_IMAGE}` and, where used, `${MCP_GUARD_IMAGE}`, with
`${ENFORCEMENT_PLATFORM}` for Proxy helper platforms. `OPERATOR_DOCKER_IMAGE` is
also launcher-supplied for the public CLI; do not add a separate controller
service. These are reserved runtime controls: never define them in the app
dotenv or `.env.example`. The launcher resolves them from shared pins and the
documented optional Proxy image selectors. Preserve the sample's published-image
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
