# Enforcement

The Enforcement API lets an Enforcement Proxy or a direct-enforcement MAS
runtime ask a Cognition Fabric Node (CFN) whether an interaction should proceed.
The caller applies the returned disposition.

Management also exposes [policy configuration APIs](policies.md). CFN reads a coherent policy context, filters assignments by the effective
protocol, direction and exact typed MAS endpoints, and attaches selected policies
and matching exceptions to the CE request. Empty selections are explicit. Missing
or invalid context prevents CE invocation and returns an operational error.

## Ask for a disposition

1. The Proxy intercepts a configured interaction and calls CFN via gRPC
   `Enforcement/GetDisposition`.
2. CFN resolves the MAS workspace and selects one associated, enabled, online
   CASA CE with an enforcing endpoint.
3. CFN calls that CE's `Evaluate` RPC and returns the corresponding action.

The request's `payload` contains `mas_id`, `source_agent_id`,
`destination_id` (or deprecated `destination_agent_id`), `trace_id`, and `span_id`. An optional top-level
`extra` map carries string metadata. CFN forwards this map to the CE with the
resolved workspace ID and `application_id` (configured MAS value, or the canonical
MAS UUID when unset or blank). The destination value may identify an agent, model
gateway, or MCP server. CFN passes that identifier through to the CE. The
response contains `action` and `modify`.

| CE outcome | CFN response | Caller behavior |
| --- | --- | --- |
| `DECISION_ALLOW` | `ACTION_ALLOW` | Allow the interaction to proceed. |
| `DECISION_DENY` | `ACTION_BLOCK` | Block the interaction. |
| `DECISION_MODIFY` | `ACTION_MODIFY`, `modify=true` | Apply the caller's handling for a modification request. Delivering rewritten content is planned. |
| Unspecified or unknown | `ACTION_UNSPECIFIED` | Apply the caller's failure policy. |

CFN returns a gRPC error when no CE is eligible or an evaluation fails.
Message injection is planned.

Optional `protocol` is UNSPECIFIED (0), LLM (1), A2A (2) or MCP (3). Known explicit
values take precedence. When omitted/zero, CFN uses the already-fetched MAS
inventory: an exact destination match to an agent's runtime `agent_id` infers A2A;
a match to an MCP server's `id` infers MCP. Unmatched or ambiguous IDs and unknown
nonzero enum values remain unspecified. Upgraded CFN verifies the returned
MAS/workspace identity before inference and validates the opt-in policy context
before CE invocation: missing, null or malformed inventories produce
`POLICY_CONTEXT_INVALID` before CE invocation, including for explicit protocols
and LLM requests.
CFN uses the same resolved protocol for the CE request and its own audit;
Proxy-submitted audit records retain their original protocol. CFN forwards both
equal destination names to the CE and rejects conflicting aliases. See the
[request metadata contract](https://github.com/ioc-project/cognition-fabric/blob/main/api/enforcement/docs/proxy-audit-ingestion.md#protocol-and-destination-metadata).

Optional `direction` is UNSPECIFIED (0), REQUEST (1) or RESPONSE (2). CFN always
assigns the corresponding CE direction; missing, zero and unknown values become
UNSPECIFIED. It never infers direction. Source/destination remain the initiating
caller/callee for both phases: A's call to B and B's reply both identify A/B,
with different direction values. An independently initiated B-to-A call is a new
request. CFN's audit records known direction as `request`/`response` and otherwise
omits it. Template CE logs direction next to the request's correlation IDs.

## Record the result

The Proxy can submit finalized evidence through the separate
`Enforcement/AppendAuditRecord` RPC. Its `record` includes a stable producer
`audit_record_id`, MAS and interaction correlation fields, and the record's
protocol and route. For final mediation, `returned_disposition`,
`applied_outcome`, and `upstream_invocation` capture the decision and what
happened when the Proxy applied it.

Optional Proxy audit `direction` retains the producer's original enum and
presence; CFN does not infer it or rewrite historical records.

CFN returns the `audit_record_id` after storing the record. An identical retry
returns the same acknowledgment without creating another row. CFN rejects
invalid records and conflicting contents under an existing producer ID.

The Management UI shows the Proxy and CE audit records for the MAS. Group them
by trace ID to see the decision and the result of mediation. The
[quickstart](getting-started/quickstart.md#read-the-audit-trail) walks through
that view with NOA.

See the [Enforcement proto](https://github.com/ioc-project/cognition-fabric/blob/main/api/enforcement/proto/enforcement/v1/enforcement.proto),
[Proxy audit ingestion contract](https://github.com/ioc-project/cognition-fabric/blob/main/api/enforcement/docs/proxy-audit-ingestion.md),
and [Enforcement Proxy project](https://github.com/ioc-project/enforcement-proxy)
for integration details.
