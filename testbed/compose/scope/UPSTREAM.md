<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# SCOPE deployment assets

These assets follow SCOPE tag `backend-v1.2.0`, commit
`a5eea6b274228c5be51af0c2f94c16d9293608ac`, under the
[Apache-2.0 licence](upstream/LICENSE).

The [upstream Compose deployment](https://github.com/ioc-project/scope/blob/a5eea6b274228c5be51af0c2f94c16d9293608ac/deploy/docker-compose/docker-compose.yml)
supplies the worker bundles, native environment settings, queues, UI feature
flags and API/cache settings integrated into `compose.yaml`. The testbed uses
published images, component DNS aliases and its own namespaced settings.

| Included file | Public upstream file | Adaptation |
| --- | --- | --- |
| `config/mce_config.yaml` | `deploy/docker-compose/config/mce_config.yaml` | Verbatim |
| `config/stateful_eval_config.yaml` | `deploy/docker-compose/config/stateful_eval_config.yaml` | Verbatim |
| `config/cognitive_failure_config.yaml` | `deploy/docker-compose/config/cognitive_failure_config.yaml` | Verbatim |
| `config/nginx.conf` | `deploy/docker-compose/config/nginx.conf` | Component DNS aliases |
| `init/clickhouse.sh` | `deploy/docker-compose/scripts/clickhouse-setup.sh` | Bounded waits and identifier validation |
| `init/session-end-trigger.sh` | `deploy/docker-compose/scripts/session-end-trigger.sh` | Bounded startup, HTTP authentication headers, JSON encoding, readiness, persistent notifications, a delivery ledger and query-only stdin isolation |

All upstream paths in the table are relative to the
[pinned public source](https://github.com/ioc-project/scope/tree/a5eea6b274228c5be51af0c2f94c16d9293608ac).
Copied files preserve the upstream Cisco copyright and Apache-2.0 notice.
Adapted copies include a prominent modification notice and their pinned URL.

The testbed collector config in `compose/infra/otel/config.yaml` integrates
settings from the pinned SCOPE
[collector configuration](https://github.com/ioc-project/scope/blob/a5eea6b274228c5be51af0c2f94c16d9293608ac/deploy/docker-compose/config/otel-collector-config.yaml),
including table names, retry settings and memory limiting. It also exports
logs to the CF integration event exporter. The collector and Compose files
remain CF-authored integration files with their existing copyright notice.
