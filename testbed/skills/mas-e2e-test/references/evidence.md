<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# Minimal public evidence recipes

These are read recipes for one selected interaction, not a component test suite.
Resolve the actual deployed contract and base URLs first. No command below
authorizes a new app action, a data mutation or a repair.

## Resolve only what the selected action needs

The testbed README describes host ports and `task status` URLs. Inspect only
relevant units; unrelated unready services do not block this smoke test.
Runner metadata can identify the project, app directory and readiness URL;
the app README/API defines its real operation. A readiness URL is not the app
operation. Native variable names and protocols belong to that app.

Use the supplied Management origin, or the matching bundle's `management_url`
(standard local default `http://127.0.0.1:9000`). Its `/api/openapi.json` or
`/api/docs` describes the deployed administrative read API. Useful reads:

| Request | Purpose |
| --- | --- |
| `GET /api/workspaces` | Resolve actual workspace IDs and CFN assignment. |
| `GET /api/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}` | Confirm canonical MAS, runtime agents/MCP identities and current CE associations. |
| `GET /api/cognition-engines?cfn_id={cfn_id}` | Read declared CE kind, status and eligibility using the deployed schema. |

An enforcing CE must be associated with this MAS, enabled/online and eligible
under the deployed CF contract (currently CASA with an enforcing endpoint).
Do not select by an example CE name or require every registered CE to run.
The real selected CE is established by this interaction's evidence, not by list
order or static registration alone.

Workspace `cfn_id` identifies a node, not an address. When a CFN HTTP address is
needed, use the matching bundle's `mas.json` `cfn_url` (standard local default
`http://127.0.0.1:9002`) or supplied input. Do not construct it from node-reported
IP/port or the Proxy's container-facing gRPC address. CFN need not serve docs
routes; its [public CE contract](https://github.com/ioc-project/cognition-fabric/blob/main/api/ce/openapi/cfn-ce.yaml)
is published separately. External targets use supplied/documented endpoints.

Resolve SCOPE's full analytics gateway independently from `scope_url`, which may
point at the CF integration API (standard `8081`). The full gateway is normally
`http://127.0.0.1:8083`, with API prefix `/api/v1`; read its configured URL from
testbed status/configuration or user input, accounting for overrides. Defaults
apply only to the standard local stack. Do not guess ports or duplicate the API
prefix when joining paths.

## One Proxy/CF/CE interaction

With a managed app, `task mas:status -- --instance NAME` and
`task proxy:logs -- --instance NAME --tail 100` expose public Proxy status/logs.
Use them only when already available; do not bootstrap tooling or read opaque
`proxy-state/`. External apps use their public Proxy evidence. Static Active is
availability, not proof this request was mediated.

Use Management's public audit reads, adapting to its deployed schema:

```text
GET /api/audit-events/?audit_type=CE_INVOKED&page=0&pageSize=100
GET /api/audit-events/?audit_type=PROXY_MEDIATED&page=0&pageSize=100
```

Match locally on canonical MAS and the fresh trace/span/request mapping from the
app action. `audit_information` carries correlation and producer evidence;
`audit_resource_identifier` is the MAS association, not the SCOPE application ID.
For CF's own audit, the recorded CE ID/endpoint/name identifies the invoked CE.
Check actual invocation, successful RPC/result and returned disposition using
the fields the deployed contract exposes. A failed RPC or `CE_NOT_INVOKED` does
not establish CF-to-CE success. Policy BLOCK is a completed decision, not an
automatic transport failure. See the [public audit contract](https://github.com/ioc-project/cognition-fabric/blob/main/api/enforcement/docs/proxy-audit-ingestion.md).

A real `PROXY_MEDIATED` record is useful proof; documented public Proxy
decision/access evidence with the same fresh mapping can serve when that producer
does not publish an audit. Never insert a synthetic record or call CFN directly
to fill the gap, and do not count records marked synthetic/mock as live proof.
A CF audit alone does not prove the app used the Proxy.

Stop after one matching representative interaction. Page within the evidence
deadline only as needed; `pageCount` is the current page's row count, not the
total. Incomplete paging, auth errors or no match within the bound are not proof
that a record never existed. Do not claim unavailable fields were verified.

## Find this interaction in SCOPE

Use the version-matched [public SCOPE OpenAPI](https://github.com/ioc-project/scope/blob/a5eea6b274228c5be51af0c2f94c16d9293608ac/backend/api/specs/scope_openapi.yaml).
The pinned full-stack contract provides these read-only shapes:

| Request | Fields relevant to lookup |
| --- | --- |
| `GET /api/v1/sessions/?start_time=...&end_time=...&limit=...` | `sessions[].session_id`, `timestamp`; candidates only. |
| `GET /api/v1/sessions/{session_id}/spans?limit=...&offset=...` | `spans[]`: `span_id`, `session_id`, `timestamp`, optional `parent_span_id`, `span_attributes` and links. |
| `GET /api/v1/spans/{span_id}` | `spanDetails`: `spanId`, name/type and `attributes` key/value entries. Do not assume undocumented session or own-trace fields. |
| `GET /api/v1/realtime/sessions/{session_id}/events?limit=...` | `session_id`, `events`, `has_more`; inspect only documented event correlation fields. |

The cross-branch join is the observed fresh W3C trace/span relationship. A supplied
`traceparent` helps only if propagation is actually observed. Compare trace IDs
when exposed. The pinned span metadata does not promise its own trace-ID field:
an exact fresh `span_id` match back to the CF/Proxy request, with the run's timing
and identity mapping, is sufficient for this smoke handoff. A documented
parent/child relation is also valid; do not demand identical span IDs at every
hop. `links_trace_id` identifies links, not the span's own trace.

Keep canonical CF MAS UUID, emitted telemetry application ID and SCOPE-native
session key separate. Never derive one from an opaque prefix. The bundled SCOPE
initialization removes the prefix through the first underscore from emitted
`session.id`; raw app session values may therefore differ from API keys. This
is a deployment caveat, not a universal normalization rule for MAS apps.

When a usable SCOPE-native session is returned by the app/documented telemetry,
query its spans. Otherwise use bounded recent public session discovery and
candidate spans to locate the known fresh span. Public span details can help
only when their documented data supplies a mapping. A candidate session ID,
time range, app name or shared application ID never grants PASS by itself.
Multiple deployments can emit the same application ID, and session prefixes
can collapse to the same stored key. Require the exact fresh relationship;
ambiguous matches, malformed responses or unavailable public evidence stay
UNVERIFIED. Do not substitute historical dashboard data or database queries.

No completed graph, embedding, metric computation, full analysis or idle-session
wait is required. Optional detective output counts only when naturally produced
for this same interaction within the existing observation window; do not trigger
another request or analysis to obtain it.

## Small evidence record

Record target/instance when known, actual action and UTC bounds, app/Proxy/CF/SCOPE
correlation IDs, each handoff's status/reason and selected public proof references.
Keep optional detective observations separate. Missing fields remain explicitly
unknown; do not fabricate IDs to make the record look complete. Extract and
redact needed fields rather than saving full provider responses or audit/log
bodies. Put the small result table in `report.md` and the same selected facts in
`evidence.json`, under the private run directory defined by the common skill.
