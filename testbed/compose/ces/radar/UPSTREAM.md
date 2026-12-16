<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# RADAR image integration

The testbed consumes published [RADAR](https://github.com/ioc-project/ce-radar)
images without building or copying the upstream application. Independent pins
and overrides are in `versions.yaml`:

| Artifact | Tag | Image-labelled source revision |
| --- | --- | --- |
| `ghcr.io/ioc-project/container-images/ce-radar` | `1.0.0` | `9c7469fcd9bdcadc6d20d32bdaa3ee77f8e05d0b` |
| `ghcr.io/ioc-project/container-images/ce-radar-ui` | `0.1.0` | `9b152a0755bd8611ab3cc203b4612dfe96e79570` |

Both tags provide Linux amd64 and arm64 images. The backend and UI share the
`belief-rogue-detector-result/v6` format. A backend image version does not imply
the same UI version or behavior from the upstream main branch.

Public integration references:

- [CFN registration and lifecycle](https://github.com/ioc-project/ce-radar/blob/9c7469fcd9bdcadc6d20d32bdaa3ee77f8e05d0b/docs/integration/cfn.md)
- [SCOPE integration API](https://github.com/ioc-project/ce-radar/blob/9c7469fcd9bdcadc6d20d32bdaa3ee77f8e05d0b/docs/integration/scope-api.md)
- [Session handling](https://github.com/ioc-project/ce-radar/blob/9c7469fcd9bdcadc6d20d32bdaa3ee77f8e05d0b/docs/detection/sessions.md)
- [Cognition Store outputs](https://github.com/ioc-project/ce-radar/blob/9c7469fcd9bdcadc6d20d32bdaa3ee77f8e05d0b/docs/detection/store.md)
- [Exporter rule](https://github.com/ioc-project/ce-radar/blob/9c7469fcd9bdcadc6d20d32bdaa3ee77f8e05d0b/deploy/event-exporter-rules.yaml)
- [Published UI settings and probe](https://github.com/ioc-project/ce-radar/blob/9b152a0755bd8611ab3cc203b4612dfe96e79570/frontend/docker-compose.yml)
- [UI data source](https://github.com/ioc-project/ce-radar/blob/9b152a0755bd8611ab3cc203b4612dfe96e79570/frontend/src/detector/source.ts)
- [Upstream Apache-2.0 licence](https://github.com/ioc-project/ce-radar/blob/9c7469fcd9bdcadc6d20d32bdaa3ee77f8e05d0b/LICENSE.txt)

The CF-authored Compose fragment maps namespaced settings to native RADAR
settings, sets HTTP/gRPC listen ports to 9100/50052, publishes loopback ports,
and joins the shared network. The backend image supplies its HTTP healthcheck;
the UI Compose probe follows its upstream Compose file. Both services follow
their upstream hardening with all capabilities dropped and no new privileges.
The renderer preserves the editable exporter base and adds the upstream session
lifecycle rule when RADAR is selected. It supplies inline Compose config content
with a content-derived source name so configuration changes recreate the exporter.
An explicit custom exporter configuration file remains authoritative.

The upstream full-stack launcher, source builds, shared environment and CF
submodule are not dependencies. Use this folder's setup and selection instructions
in the testbed README.
