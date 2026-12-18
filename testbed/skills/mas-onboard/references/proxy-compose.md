<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# Proxy Compose scaffold

Use this reference when generating the app's `compose.yaml`. All output paths
are relative to the testbed root. Combine these generic public Proxy inputs with
the selected application's verified services and settings. This fragment is not
a runnable MAS: supply real application images, commands, healthchecks, native
connection settings, helpers and canonical identities through the bundle contract.

Read the pinned public
[agent prerequisites](https://github.com/ioc-project/enforcement-proxy/blob/ioc-proxy-cli-v0.8.2/portal/docs/quickstart/agent.md),
[Compose runtime guide](https://github.com/ioc-project/enforcement-proxy/blob/ioc-proxy-cli-v0.8.2/deployments/compose/enforcement-proxy-runtime/README.md)
and [identity contract](https://github.com/ioc-project/enforcement-proxy/blob/ioc-proxy-cli-v0.8.2/docs/specs/adapter-setup.md#deployment-identity-input).
The public CLI owns the controller and generated routes, certificates and bindings.
Do not copy Proxy implementation or optional upstream build entries into the bundle.

## Runtime helpers

This example includes MCP guard wiring. `proxy-network` is a namespace/network
anchor; its name and `agent-net` are app-owned examples. The `envoy`,
`sidecar-installer`, `traceparent-wasm-installer` names and `envoy` profile are
inputs to the public runtime. The launcher supplies every image/platform variable
shown here from its pinned catalogue. Do not define those controls in app dotenv.

```yaml
# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

services:
  proxy-network:
    image: ${MCP_GUARD_IMAGE:?Use the MAS launcher}
    platform: ${ENFORCEMENT_PLATFORM}
    entrypoint: [/bin/sh, -c, "sleep infinity"]
    extra_hosts: [host.docker.internal:host-gateway]
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    networks:
      default: {}
      platform: {}
      agent-net:
        aliases: [envoy]
    healthcheck:
      test: [CMD-SHELL, "kill -0 1"]
      interval: 10s
      timeout: 2s
      retries: 3

  mcp-ingress-guard:
    image: ${MCP_GUARD_IMAGE}
    platform: ${ENFORCEMENT_PLATFORM}
    network_mode: service:proxy-network
    cap_drop: [ALL]
    cap_add: [NET_ADMIN, BPF]
    security_opt: [no-new-privileges:true, seccomp:unconfined, apparmor:unconfined]
    depends_on:
      proxy-network:
        condition: service_healthy

  envoy:
    image: ${ENVOY_IMAGE:?Use the MAS launcher}
    profiles: [envoy]
    platform: ${ENFORCEMENT_PLATFORM}
    network_mode: service:proxy-network
    healthcheck:
      start_interval: 10s
      start_period: 60s
    depends_on:
      mcp-ingress-guard:
        condition: service_completed_successfully

  sidecar-installer:
    image: ${SIDECAR_IMAGE:?Use the MAS launcher}
    profiles: [envoy]
    platform: ${ENFORCEMENT_PLATFORM}

  traceparent-wasm-installer:
    image: ${TRACEPARENT_WASM_IMAGE:?Use the MAS launcher}
    profiles: [envoy]
    platform: ${ENFORCEMENT_PLATFORM}

networks:
  default: {}
  platform:
    external: true
    name: ioc-testbed
  agent-net:
    internal: true
```

For multiple agent services, declare private mediated networks as required by
their real connections and attach the anchor with alias `envoy` on each. Keep
mapped agents off the shared external `platform` network. If specifying subnets,
choose disjoint ranges with capacity for all attached helpers and workloads;
project names do not prevent overlap. Proxy-generated networks are managed by
the runtime separately. Do not change global Docker pools during onboarding.

For an MCP workload, use the app's actual supported configuration to bind its
native listener on a protected loopback port, for example `127.0.0.1:8001`,
and use `network_mode: service:proxy-network`. Make the workload depend on
`mcp-ingress-guard` completing successfully. Its effective healthcheck must probe
its real listener. Set callers' supported `MCP_SERVER_URL` to that native MCP
service/port/path so the controller can discover and mediate it. The controller
owns mapped agent and MCP activation; the owner recipe is its declarative input.

Without MCP, omit the MCP workload/mapping, ingress guard and dependencies on
that guard. Retain the namespace anchor if it hosts Envoy. Do not invent an MCP
server or an identity merely to use this fragment. The anchor can use the
launcher-provided utility image above independently of an MCP registration.

Put only prerequisite helpers such as the anchor and optional guard, API and
telemetry relay in `prepare_services`. Do not put mapped workloads, Envoy or its
artifact installers there. Helper dependencies must not start mapped workloads.

## Native application, ingress and telemetry

Use prebuilt app images resolved through the app's `versions.yaml`. Published is
the default; explicit local entries require a Docker ID pin. Use the launcher-
injected native platform through an app-owned `platform_variables` setting when
the recipe needs one. Every mapped app service needs its own real readiness
probe; an anchor's process health does not qualify the application.

Preserve supported native `A2A_HTTP_URLS`, `MCP_SERVER_URL` and
`AI_GATEWAY_BASE_URL`/`OPENAI_BASE_URL` connection inputs. HTTP clients must consume
generated TLS trust/client settings. The public runtime supplies canonical
`MAS_ID`, `WORKSPACE`, `AGENT_ID`/`MCP_SERVER_ID`; use the returned CF identities,
not aliases or guessed UUIDs. Preserve Observe activity/correlation metadata.

When a public ingress is needed, use an app-supported API or a forwarding helper
outside controller-fenced workloads. Give a forwarding helper one non-internal,
app-owned network (for example `api-net: {}`) for its loopback `ports:` binding,
plus a separate `internal: true` ingress network shared only with its target
agent. The target agent also keeps its own anchor-mediated network with the
`envoy` alias on the anchor. Declare the helper-to-agent `trusted_ingress_peers`;
do not place the target agent on the API's non-internal network. Keep the helper's
config inside the bundle and use the app's actual endpoints. Declare that
helper/port/path in `mas.json.readiness`.

Configure the app's supported OTLP setting to a reachable telemetry destination.
A collector relay helper can bridge private app networks to `ioc-testbed` and
forward to `http://ioc-testbed-otel:4318`. Declare its prebuilt image in app
versions, copy its collector config into the bundle and mount it read-only.
If the MCP namespace reaches the relay through the default network, give that
relay an instance-private alias on `default` and use it in the MCP OTLP setting;
do not advertise the alias on the shared platform network. This prevents one
instance resolving another instance's relay. The application still owns its
tracing application ID; record it accurately in onboarding.
