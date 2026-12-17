<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# Independent MAS examples

The platform and each MAS have separate configuration and lifecycle. Run all
commands below from `testbed/`. Platform `up`, `status`, `check`, `down` and
`delete` do not load application dotenv files or manage MAS containers.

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

For a fresh clone, clone `https://github.com/ioc-project/cognition-fabric.git`,
enter `cognition-fabric/testbed`, and follow the
[platform setup](https://github.com/ioc-project/cognition-fabric/blob/main/testbed/README.md#setup)
in the included testbed README:
copy the platform `.env.example` to `.env`, configure its secrets and SCOPE
provider settings, then run `task up`. A copied testbed uses the same steps.
The optional MAS helper uses uv's isolated Python 3.11 launcher and does not
require a Python virtual environment, packages, application source or builds.
Selected Proxy and NOA images support Linux amd64 and arm64; the daemon's native
architecture is used. Each instance has its own Proxy and native controller.
The recipe's healthcheck `start_interval` requires Engine API 1.44 (Engine 25+).

## NOA A2A

1. Start the configured platform with `task up` and inspect `task status`.
2. In CF UI (`http://localhost:9001` by default), create a MAS in JSON mode using
   `samples/mas/noa-a2a/noa-a2a-mas.json`. This declares four agents, their MCP
   tools/provider bindings, topology and `application_id=noa-trip-planner-mas`.
   Keep the intended CASA CE (for example Template) enabled, online and associated
   with the MAS. RADAR can also be associated for its detection flow.
3. Read back the saved MAS UUID and its `mcp_servers[0].id` through the UI or
   `GET http://localhost:9002/api/multi-agentic-systems/<MAS_UUID>?metadata=true`.
   Configure the app's own files:

   ```sh
   cp samples/mas/noa-a2a/.env.example samples/mas/noa-a2a/.env
   mkdir -p samples/mas/noa-a2a/private
   cp samples/mas/noa-a2a/identities.example.json samples/mas/noa-a2a/private/identities.json
   ```

4. In the app `.env`, set `AI_GATEWAY_BASE_URL`, `AI_GATEWAY_API_KEY` and
   `NOA_LLM_MODEL` to an accessible OpenAI-compatible provider/model. These are
   native NOA settings; the helper passes them unchanged. `NOA_API_PORT` defaults
   to `8125`; `NOA_OTLP_UPSTREAM` defaults to `http://ioc-testbed-otel:4318`.
   `NOA_NETWORK_PREFIX` defaults to `10.203.0`; choose a free prefix for this
   instance as described under [network allocation](#noa-network-allocation).
   Nothing is copied or inherited from the platform or another workspace dotenv.
5. In the private identity JSON, replace the two UUID placeholders with the
   saved MAS and MCP UUIDs. The supplied workload references match instance
   `trip-one`, whose Compose project is `ioc-testbed-mas-trip-one`. If you choose
   another instance name, change each workload's project reference to match.
6. Launch in its own terminal:

   ```sh
   task run:full-mas -- --app samples/mas/noa-a2a --instance trip-one
   ```

The helper validates the native Compose configuration and canonical mappings,
checks the public CFN API, pulls published images, enrolls the native Proxy and
waits for `/ready`. It follows controller logs. Ctrl+C retires and stops only
this instance; bounded cleanup completes before the launcher exits.

From another terminal:

```sh
task mas:status -- --instance trip-one
task proxy:logs -- --instance trip-one
curl -fsS http://127.0.0.1:8125/ready
```

To submit a real model-backed trip request, with the selected provider charging
its normal usage:

```sh
curl -fsS http://127.0.0.1:8125/ask \
  -H 'Content-Type: application/json' \
  -d '{"question":"Plan a day trip to Cambridge","thread_id":"trip-example-001"}'
```

Successful application execution returns a JSON answer; a policy block or model
failure can produce an application error. The Proxy mediates configured A2A,
MCP and LLM requests and submits finalized CF audits. NOA traces flow through
its relay to the shared collector; CF audit and SCOPE views provide independent
evidence of those operations.

NOA's agents use the tracing application ID `noa-trip-planner-mas`; its tool
server uses `noa-trip-planner-mcp`. The canonical CF MAS UUID in the identity
file is a separate identity. Changing that UUID does not reconfigure the
published app's tracing. Configure onboarding to match the actual application
ID; distinct tracing identities for separate NOA deployments require support
from the application image itself.

## Configuration and simultaneous instances

`--app` identifies an app directory containing `mas.json`. Its `.env` is the
default configuration file. `--env-file` and `--identity-file` select independent
files for another instance; explicit file arguments are relative to `testbed/`,
while file references inside `mas.json` are relative to the app directory.
Precedence is app/Compose defaults, selected dotenv, then explicit `--set`
overrides. Ambient application exports are not an implicit configuration source.
To use a shell value, pass it explicitly through `--set`; prefer dotenv files
for credentials. Values are parsed as data, never sourced as shell code.

For another instance, prepare its own native dotenv, canonical mapping, MAS
onboarding, free host ports and a different free network prefix, then launch it
in a separate terminal:

```sh
task run:full-mas -- --app samples/mas/noa-a2a --instance trip-two \
  --env-file private/trip-two.env \
  --identity-file private/trip-two-identities.json \
  --set NOA_API_PORT=8126 \
  --set NOA_NETWORK_PREFIX=10.203.1
```

Every workload reference in that mapping must use `ioc-testbed-mas-trip-two`.
Use the MAS UUID whose onboarding/tracing identities actually match that app
deployment. Different app directories use exactly the same helper interface.
The instance name controls project, lock and private state; it does not select
the app or its UUID. Duplicate active instance names and occupied ports fail.
Stopping one instance does not stop any other instance or the platform.

Status, logs and shutdown read the named installation's saved configuration.
They do not require re-entering model credentials or selecting the app again:

```sh
task mas:down -- --instance trip-one
task mas:down -- --instance trip-two
```

Then stop or delete the platform deliberately if desired. Platform `delete`
does not erase MAS controller volumes. MAS shutdown stops its idle native
controller and retains its volume/locator for restart. Before permanently moving
or deleting this folder, stop the instances first. For optional permanent
cleanup, inspect the exact container/volume names in each instance's
`.local/mas/<instance>/runtime/native-controller.json`, confirm ownership labels
with `docker inspect`/`docker volume inspect`, then remove only that stopped
controller and its retained volume using `docker rm NAME` and
`docker volume rm NAME`. Do not remove the locator while retaining its volume;
the native controller deliberately refuses unproven ownership recovery. After
permanent controller/volume removal, its retired instance directory can be
removed. Never use a broad Docker prune for this workflow.

### NOA network allocation

`NOA_NETWORK_PREFIX` is the first three IPv4 octets, for example `10.203.0`.
The recipe creates seven distinct `/29` subnets at last-octet offsets
`0`, `8`, `16`, `24`, `32`, `40` and `48`: by default, `10.203.0.0/29` through
`10.203.0.48/29`. They reserve 56 addresses altogether. Each network has eight
addresses, leaving five container addresses after the network, broadcast and
bridge gateway reservations. The busiest declared network, `default`, connects
four containers: the MCP network owner, telemetry relay and two artifact
installers. `/29` is the smallest common size that accommodates this recipe.

Select a prefix that does not overlap another Docker network or LAN/VPN range.
Each simultaneous NOA instance must use a different free prefix in its own
dotenv or through `--set NOA_NETWORK_PREFIX=...`; project names alone do not
separate IPv4 address allocations. Docker assigns individual container IPs;
application connections continue to use service names.

These settings cover only the seven networks declared by this NOA recipe.
The shared `ioc-testbed` network is external, and the five private networks
generated by the pinned Proxy retain Docker's default subnet allocation.
Changing a prefix or subnet size requires recreating the instance's networks:
run `task mas:down -- --instance NAME`, then its `task run:full-mas` command with
the selected configuration. The helper does not resize an existing network or
change Docker's global address pools.

## Add a Docker MAS through data files

Supply another directory under `samples/mas/` with:

- Published-image `compose.yaml`, its native `.env.example` and required assets.
- `versions.yaml` using the included example's `images` schema. Full image
  references override per-image tags. App-specific override names are app-owned.
- A canonical identity JSON using `workspace`, `mas_id`, `workloads` and optional
  `external_destinations`. Workloads identify Compose project/service and either
  `kind=agent`/`agent_id` or `kind=mcp_server`/`mcp_server_id`. An external
  destination's `setting` names the app's native URL variable; its `agent_id`
  is not an onboarded agent.
- A version-1 `mas.json` as illustrated by NOA: `compose_file`, `versions_file`,
  `identity_file`, `prepare_services`, and `readiness` (`service`, container
  `port`, HTTP `path`). Optional fields are `trusted_ingress_peers`, `cfn_url`,
  `application_id`, `platform_variables` and `proxy_environment`.

`prepare_services` lists the recipe's prerequisite services. The controller
owns mediated workload activation. Keep mapped agents on private mediated
networks, expose app APIs only on loopback, and configure the Proxy's network
anchor/telemetry relay to join external network `ioc-testbed`. Native Envoy
integration retains its sidecar/WASM installers and MCP guard where applicable;
the NOA recipe demonstrates these contracts. The named readiness port must have
exactly one host binding. All source/configuration paths remain inside testbed;
bind sources, build contexts and fixed `container_name` values outside these
rules are rejected. Published image overrides still require explicit versions.
Use explicit Compose `environment` entries resolved from the selected app dotenv;
source `include`, `extends`, `env_file` and `build` entries are rejected before
Compose can read additional files. Named volumes use the local driver without
host-bind/custom-driver options; host/foreign-container namespaces and inherited
container filesystems are outside this helper's recipe contract.

No per-app Python adapter, central application registry, forced application
variable prefix or platform dotenv changes are required. The shared helper
consumes these files. MAS apps can also use their own launch tooling and connect
to the existing public CFN/telemetry interfaces directly.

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

`cfn_url` defaults to host `http://127.0.0.1:9002`; the Proxy defaults to
container DNS `ioc-testbed-cfn:9003`. The recipe's telemetry relay uses container
DNS `ioc-testbed-otel:4318`. Explicitly configure app endpoints when platform
ports/services differ. The helper requires the existing `ioc-testbed` network,
even for external endpoint overrides; it never creates another platform.

## Troubleshooting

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
  then `mas:down` before retrying. Inputs and native state are retained. Cleanup
  failure is reported rather than silently deleting controller state.
