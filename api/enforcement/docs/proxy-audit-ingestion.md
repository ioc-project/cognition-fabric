# Proxy audit ingestion

CFN accepts finalized Proxy evidence through
`ioc.cf.enforcement.v1.Enforcement/AppendAuditRecord`. CF owns the
[proto](../proto/enforcement/v1/enforcement.proto) and generated client.
The [Enforcement Proxy](https://github.com/ioc-project/enforcement-proxy)
uses CF's generated client to deliver finalized records directly to CFN.
See the [Proxy delivery contract](https://github.com/ioc-project/enforcement-proxy/blob/main/docs/specs/audit-persistence-settings.md)
for its bounded queue, retries and receipt handling.

CFN's own `GetDisposition` audit is a separate, asynchronous best-effort write.
`AppendAuditRecord` acknowledges a committed record.

## Records and validation

One unary request contains `record: AuditRecord`. CFN accepts final Envoy
mediation records, sender authorizations and response observations, and
OpenShell middleware authorizations and response observations. Each record has a
canonical UUID `audit_record_id` and a valid `recorded_at`. An observation may
arrive before its linked authorization. The link is not a database foreign key.

Validation follows the Proxy codec's variant rules, including optional presence,
enum combinations, form metadata and observation identities. Middleware variants
carry an OpenShell `MiddlewareContext` with evaluation, request, gateway and
sandbox IDs plus the observed HTTP target. Middleware authorization may include
a bounded request capture in the top-level `submitted_form`; its `redacted`
flag indicates whether the Proxy redacted matching content. It cannot
assert an applied outcome or upstream invocation. Its trace, span and destination
may be absent only for a `local_validation` rejection with an unspecified CF
disposition; MAS and source-agent identities remain required. No synthetic trace
is added.

Middleware response observations carry a distinct authorization record UUID,
ordered timestamps, latency, terminal classification, optional HTTP status and
body/stream flags. They cannot assert a CF disposition, application outcome,
upstream invocation or top-level captured body. Any captured response form belongs
in `middleware_response_observation.response_form` and requires `body_observed`;
a complete stream requires an observed body and the normal terminal reason. These
records describe supervisor evidence, not receiver execution or remote business
success, so their operational `success` remains unset.

PostgreSQL JSONB cannot represent U+0000 inside text, including metadata keys and
values. Such records receive `INVALID_ARGUMENT` before storage. This is a storage
restriction in addition to the Proxy codec's rules and belongs in the integration
handoff. Arbitrary byte captures, including zero bytes, remain valid as base64.

Captured bodies may be **at most 1 MiB each**; the complete serialized protobuf
append request, including metadata/envelope, may be **at most 4 MiB**. CFN's
receive transport limit is **8 MiB** so application size violations can reach
validation and return `INVALID_ARGUMENT`. These limits cover the inspected Proxy
defaults (4 KiB capture; 64 KiB in its minikube profile). The Proxy must cap its
configuration and complete requests accordingly before delivery is enabled;
there is no negotiation or receiver-side truncation.

Requests above the hard transport cap never reach the handler and can still get
`RESOURCE_EXHAUSTED`. Configure capture limits to fit the append request cap.

## Storage and acknowledgements

Keep the shared `audits` table and generic entity. Add only nullable `outcome`
and nullable internal `source_record_id`, with a unique index on
`(source, source_record_id)`. CFN producer IDs remain null.

Proxy rows use:

- `source=PROXY`, `resource_type=ENFORCEMENT_PROXY`, `audit_type=PROXY_MEDIATED`.
- An empty `resource_identifier`: the record identifies no Proxy instance.
- `audit_resource_identifier=mas_id` when it fits 128 characters, otherwise empty.
- Full MAS/trace/span/source-agent/destination-agent IDs in `audit_information`,
  using the same snake_case keys as CFN. Add no identity columns.
- The complete source record in JSONB, with original protobuf enum names and
  captured-form flags/bytes. An internal `_cf_protobuf_unknown_fields` member is
  present only when needed to preserve unknown wire fields at any message level.
- `created_on=recorded_at`, `last_modified_on=initial ingestion time`, and the
  existing zero-UUID system actor for both actor ID fields.

An atomic insert commits before `OK {audit_record_id: <submitted ID>}`. Repeating
the same ID and message value returns the same receipt without changing the row.
Map order/JSON formatting do not affect equality. Different contents under the
same ID return `INVALID_ARGUMENT` without overwriting anything. A lost receipt
after commit can be retried safely.

| Failure | gRPC code |
| --- | --- |
| Validation, application size limit, conflicting ID, known PostgreSQL text-data rejection | `INVALID_ARGUMENT` |
| Missing/disconnected/unavailable storage | `UNAVAILABLE` |
| Unexpected internal/storage failure | `INTERNAL` |
| Deadline/cancellation | `DEADLINE_EXCEEDED` / `CANCELED` |

CFN preserves the incoming deadline and uses it for the storage transaction.
The RPC handler validates the request envelope and its serialized size,
including unknown fields, before passing the record to the shared audit event
builder. The builder validates the record and maps it without applying an
RPC-envelope size limit.
PostgreSQL text-length (`22001`) and character encoding/translation
(`22021`, `22P05`) errors are permanent record rejections. Other class-22 errors,
such as server-expression failures, remain `INTERNAL` rather than causing the
Proxy to discard potentially valid evidence.

## Outcomes and operational success

The shared optional outcome is a normalized event result. Preserve source values
unchanged under JSONB `outcome` (CFN) or `applied_outcome` (Proxy).

| Source | Canonical outcome |
| --- | --- |
| CFN `DECISION_ALLOW` / Proxy `APPLIED_OUTCOME_ALLOWED` | `ALLOW` |
| CFN `DECISION_DENY` / Proxy `APPLIED_OUTCOME_BLOCKED` | `BLOCK` |
| CFN `DECISION_MODIFY` | `MODIFY_REQUESTED` |
| CFN operational `ERROR` | `ERROR` |
| Proxy `APPLIED_OUTCOME_DEGRADED` | `DEGRADED` |
| Proxy `APPLIED_OUTCOME_UNSUPPORTED` | `UNSUPPORTED` |
| Unspecified/unmappable outcome | `UNKNOWN` |

Authorizations and legacy observations with unspecified application state remain
`UNKNOWN`. Historical CFN disposition outcomes are backfilled without rewriting
JSONB or identifiers/timestamps/success; absent historical outcomes stay null.
The migration is repeatable. New CFN disposition writes populate the same field.

CFN success semantics stay as defined in the [disposition spec](../../../docs/specs/disposition-audit.md).
Proxy success is null for mediation, authorization and OpenShell middleware
records. For sender response observations, an observed reply with no error or a
completed policy block (`error_code=blocked`) is true. Reported transport,
timeout, cancellation, remote and authorization-unavailable errors are false.
This describes the recorded transport/application step, never attests successful
remote business execution, and is independent of applied outcome.

## Reads, filters and UI

Management returns optional `outcome` alongside the existing source and JSONB.
`source_record_id` remains internal. `outcome=ALLOW|BLOCK|MODIFY_REQUESTED|ERROR|
DEGRADED|UNSUPPORTED|UNKNOWN` filters every producer before count/pagination.
Legacy `decision=allow|block|modify` maps to the corresponding common outcomes.
Conflicting decision/outcome filters return HTTP 400. Status independently filters
`success=true|false`; null outcome/status matches only the corresponding All.

The UI event selector includes `PROXY_MEDIATED`, and its Outcome selector uses the
common filter. The Actor column shows the recorded CE name/ID for CFN and
`proxy` for Proxy rows in both grouped and ungrouped views. Canonical outcome
drives both rows and trace counts, using the same labels as the filter for every producer: Allow, Block,
Modify requested, Error, Degraded, Unsupported and Unknown. Source-specific
decisions remain in JSONB. Older responses without outcome fall back to the
preserved nested source value. Missing success is not a failure.

Proxy rows match a MAS through the association or full JSONB MAS ID when the
association is absent/too long. Trace and agent fields come from the common JSONB
keys. Missing, blank or explicitly truncated traces do not merge unrelated rows.
The full record remains available through JSON expansion/copy.

## Rollout and qualification

Deploy **Management → CFN → UI → enable Proxy forwarding**. CFN must support the
new event/outcome filters before the UI sends them. Run catch-up outcome backfill
after old CFN writers stop. Disable dependent forwarding/filters before rolling
back; keep additive columns and stored evidence.

Startup migrations take a stable PostgreSQL transaction advisory lock before
schema inspection, serializing cooperating CFN nodes through DDL and backfill.
Commit or rollback releases the lock. Old versions without this lock do not
participate. After all old writers finish, restarting a new node reruns the
backfill for any remaining eligible rows with a null outcome.

After commit, CFN logs `audit backfill completed` at INFO with
`backfill=cfn_disposition_outcome` and `rows_updated`, including zero when no rows
need updating. A failure to update any row rolls back the entire migration.
Any migration or commit error logs `audit migration failed` at ERROR with the
backfill name and error, and propagates to the fatal startup error. A failed
transaction never logs backfill completion.

CFN currently serves plaintext gRPC; the local profile can explicitly use that.
Production transport must be aligned with the Proxy's TLS policy before delivery
qualification. No new application-authentication exchange is introduced here.

Run the CFN tests with an isolated `POSTGRES_TEST_DB`, Management audit tests, UI
`npm run test:audit` and type checks. The five [record fixtures](../../../cfn/pkg/audit/testdata)
cover all variants. Qualify actual Proxy delivery separately, including receipt
checking, retries, permanent errors and outage recovery.

With the `cf-mgmt/.venv` and `cf-ui/` dependencies installed, set
`CF_AUDIT_WORKSPACE_VERIFY=1` and run
`go -C cfn test ./pkg/app -run TestProxyRPCPostgresAndReadAPI -count=1 -v` from the
repository root with isolated PostgreSQL settings. This checks RPC → PostgreSQL →
CFN HTTP → Management → UI presentation helpers with live upstream calls. It does
not exercise browser layout or substitute for actual Proxy-client qualification.

A synthetic record marked `extra.mock="true"` can verify CF ingestion, persistence,
idempotent replay and CFN/Management readback. Report that evidence as mock: it does
not establish real Proxy delivery or actual forwarding.

## Protocol and destination metadata

`GetDispositionPayload.protocol` (field 6) is UNSPECIFIED (0), LLM (1), A2A (2)
or MCP (3). CFN preserves known explicit values. On omission/zero, it uses the
already-fetched MAS inventory to classify the effective destination: an exact
match to `agents[].agent_id` only means A2A; a match to `mcp_servers[].id` only
means MCP. Both inventories must be complete arrays (empty arrays are valid).
No match or a match in both inventories leaves the protocol unspecified.
Upgraded CFN verifies the returned MAS/workspace identity before inference and
validates the complete opt-in policy context before selection or CE invocation.
Missing, null or malformed inventories fail with `POLICY_CONTEXT_INVALID`,
including for explicit protocols and LLM requests. An inferred protocol from
valid inventory is retained in audits of later policy-context failures. Classification uses
runtime agent IDs, not `cf_agent_id`, names, UUID formatting or a literal `llm`
convention. It does not infer message direction or change identifier bytes.

Unknown nonzero enum values, including negative values, remain unspecified and
are not inferred. CFN sends the effective protocol to the CE and records the same
`llm`/`a2a`/`mcp` classification in its own disposition audit. Inference occurs
after a successful MAS lookup and before CE eligibility checks, so later failures
retain the classification; earlier failures can record only a known explicit
protocol. Unspecified classifications omit the audit field. No additional
Management request is made for inference.

Proxy `AuditRecord.protocol` remains a producer-defined string, including
historical values such as `http`; CFN does not rewrite or reclassify it during
`AppendAuditRecord`, replay, or audit reads.

### Direction

Optional `GetDispositionPayload.direction` (field 8) uses `Direction`:
UNSPECIFIED (0), REQUEST (1), RESPONSE (2). CFN always assigns the existing CE
`EvaluateRequest.direction` field 6. Omission, explicit zero and unknown values
(including negatives) become UNSPECIFIED. The existing CE field is a proto3
scalar: zero may be omitted on the wire and still means UNSPECIFIED to receivers.
CFN never infers direction from protocol, identifiers, action class or content.

For A calling B, source=A and destination=B for both phases: REQUEST is A's
request; RESPONSE is B's reply to that request. A new call initiated by B uses
source=B, destination=A and REQUEST. MCP tool replies likewise keep the calling
agent as source and MCP server as destination. CFN does not swap identifiers.
The Proxy classifies the intercepted operation; an independent notification or
callback is not automatically RESPONSE because its sender was the callee.

CFN's own audit stores `direction: "request"` or `"response"`; unknown/unspecified
direction omits this field. Mapping happens before validation and Management
lookup so known direction survives failure audits. Historical rows are unchanged.
CFN uses direction for [policy coverage filtering](../../ce/docs/policy-selection.md#matching),
including the unknown-direction coverage matrix.

Proxy `AuditRecord.direction` (optional field 30) uses the same enum, but is
producer evidence. CFN stores its original value and presence, including explicit
zero or future unknown enum numbers, without normalization or inference from
observation variants. Its stored JSON uses original enum names (or numeric
unknown values), as with other Proxy enum fields. Legacy records without it
remain omitted under JSON encoding and identical retries remain equivalent;
changing direction under the same producer ID is a conflicting retry.
Retry comparison also recognizes direction previously retained as unknown wire
data by an older CFN schema, without rewriting the stored historical JSON.

### Destination aliases

Optional `destination_id` is field 7 on GetDispositionPayload and field 29 on
AuditRecord. Deprecated `destination_agent_id` keeps its existing field numbers.
CFN accepts either nonempty name, accepts equal aliases and rejects conflicting
nonempty aliases. GetDisposition requires a destination; audit variants retain
their existing missing-identity exceptions. IDs are opaque and are not converted.
CFN forwards both destination names to CEs; new-only callers need an updated CFN.
Audit ingestion stores the producer's fields unchanged, and the UI displays
`destination_id` with `destination_agent_id` fallback for older records.
