# CE evaluation response

The wire definition is [ce.proto](../proto/ce/v1/ce.proto).

## Common decision

`ioc.ce.v1.CognitionEngine/Evaluate` returns `outcome` (ALLOW, DENY or MODIFY)
and the existing free-text `reason`. Existing `modified_action`, `timestamp` and
`trace_id` fields retain their meanings. This response extension leaves routing
and RPC error handling unchanged. CFN maps ALLOW to ALLOW, DENY to BLOCK, and MODIFY to MODIFY with
the existing modify flag; unspecified and unknown outcomes retain their handling.

`details`, field 10, is an optional `google.protobuf.Struct`: an object whose
values may be nested objects, arrays, strings, numbers, booleans or null.
Each call targets one CE, so no map keyed by CE name is required. CFN does not
interpret this object to decide an action or require a particular schema.
Keep the selected CE identity or its detail schema alongside it when transporting
the object separately. The sample schemas below are examples, not shared fields.

## Existing CE compatibility

CASA and other CEs can retain their current binaries and generated bindings.
No CE upgrade, regeneration, dependency change or coordinated rollout is needed.
New consumers accept responses with no `details`; old consumers ignore field 10.

All existing names, tags, wire types and enum values remain intact. The legacy
diagnostics `denial_reason` (2), `missing_context_cause` (3), `checks_run` (5) and
`context_sufficiency` (6) are deprecated and remain usable. The three singular
enums now have optional presence; `checks_run` remains repeated and empty means
no check details. A DENY does not require a CASA denial taxonomy.

Updated bindings distinguish absent enums from explicitly supplied UNSPECIFIED.
Older bindings omit zero values, so their omission cannot reveal whether a CE
assigned zero or never set the field. CFN accepts this legacy behavior. A round
trip through an old encoder can lose explicit default presence. Regenerating
bindings is voluntary and can change source APIs (Go enum fields become pointers);
binary compatibility does not promise unchanged regenerated source APIs.

## Sample adoption

Both CF-owned samples omit the four deprecated wire diagnostics. They preserve
their decisions, reasons, metadata, findings and existing evaluation behavior.

```json
{"schema":"template-ce.v1","mode":"forced","configured_decision":"deny"}
```

Go Demo CE uses `schema: demo-ce.v1`, and puts its own `checks_run`, optional
`denial_reason`, `missing_context_cause` and `context_sufficiency` inside the object.
Checks contain `check_id`, `passed` and `reason`. Its typed internal diagnostics
remain available for policy evaluation, finding attribution and logging, then
move into `details` at the RPC boundary. The sample's existing CASA registration
identity remains necessary for the current selector; this change does not broaden
CE routing.

## Audit capture

The [disposition audit](../../../docs/specs/disposition-audit.md) preserves the selected CE identity,
decision/reason and result. New audit records use `ce_response` for captured CE
response metadata and fields. CE-owned data is stored under `ce_response.details`;
legacy diagnostics from unchanged CEs are captured directly under `ce_response`.
Optional enums explicitly set to UNSPECIFIED are recorded; absent legacy defaults
are not invented. The protobuf field remains `EvaluateResponse.details`.

Historical rows keep their original `ce_details` key and omission paths. Read APIs
pass the stored JSON through, and the UI supports both names. This is a JSON key
rename within `audit_information`, not a database column/type change; no schema
migration or historical data rewrite is needed. The Go payload uses
`DispositionInformation.CEResponse` and the custom `audit.CEResponse` type.

CFN snapshots new details before asynchronous persistence. It validates them with
protojson and rejects actual U+0000 in any decoded key or string, including nested
objects and arrays, because PostgreSQL jsonb cannot store it. Literal backslash-u0000
text remains valid. NaN and infinity also cannot be represented as Struct JSON.
On failure, omit the new object, mark `ce_response.details` in `truncated_fields`,
and log the cause; preserve the original CE response and the core audit event.

The existing 16 KiB encoded budget applies to the whole `ce_response` envelope,
including escaping and legacy fields. On overflow, drop new details as a unit
first, then apply the legacy order: timestamp, echoed trace ID, trailing checks.
Never trim an empty check list. A terminal failure omits the optional envelope
with a marker instead of panicking. Marshal errors are checked, not counted as
zero-byte successes. Historical records and read-time values are unchanged.

These safeguards prevent new details from suppressing an otherwise storable core
record. Persistence remains best effort. The existing NUL gap in legacy fields,
including the main `reason`, is a separate #46 follow-up; this change does not
rewrite those fields or alter the CE's free-text explanation contract.

## Generation and verification

CFN generation uses protoc 35.1, protoc-gen-go v1.36.12 and
protoc-gen-go-grpc v1.6.2. From the repository root, `task proto` generates both CE
and Enforcement bindings; `task proto:check` compares fresh temporary output with
the current files, including uncommitted files, checking both `.pb.go` filenames
and contents under `api/ce/v1/` and `api/enforcement/v1/`.
Go and Template CE's Python bindings use the canonical protos under `api/`.
CI installs the pinned compiler/plugins and runs this check before image builds or
publication. See the [setup commands](../../../cfn/README.md#grpc-enforcement-api).
`PROTOC` can select an absolute path to the pinned compiler executable.
Run Template CE's locked generator from `samples/template-ce/`:
`uv run --frozen python scripts/generate_proto.py`;
add `--check` to check freshness without rewriting files.

The frozen pre-change descriptor and binary responses in
`api/ce/v1/testdata/legacy/` must remain independent of current generation.
Tests use private descriptor pools to avoid duplicate global protobuf names.
The [wire compatibility tests](../v1/compatibility_test.go) check frozen responses
and descriptors. The [legacy CE server tests](../../../cfn/pkg/app/grpc_legacy_test.go)
exercise CFN against unchanged wire responses, and the
[PostgreSQL audit tests](../../../cfn/pkg/audit/disposition_db_test.go) cover JSONB
storage and historical records.

## Request metadata

CFN always assigns the existing `direction` (field 6): DIRECTION_UNSPECIFIED (0),
DIRECTION_REQUEST (1) or DIRECTION_RESPONSE (2), from the optional incoming
GetDisposition direction. Omitted, zero and unknown caller values become
UNSPECIFIED. This existing proto3 scalar may omit zero in serialization; the CE
still reads UNSPECIFIED. Direction is not inferred and identifiers are not swapped:
source/destination identify the initiating caller/callee on requests and replies.
For A calling B, RESPONSE refers to B's reply to A, with source=A/destination=B.
An independent B-to-A call is a new REQUEST. Template CE logs the received enum
beside correlation IDs. See the [direction contract](../../enforcement/docs/proxy-audit-ingestion.md#direction).

CFN supplies `protocol` (field 19): UNSPECIFIED (0), LLM (1), A2A (2) or MCP (3).
A known explicit caller value takes precedence. For omitted/zero caller values,
CFN infers A2A or MCP from the effective destination's exact runtime-agent or MCP
server ID match in the fetched MAS inventory. Unmatched or ambiguous IDs and
unknown nonzero enum values remain UNSPECIFIED. Upgraded CFN validates the
returned MAS/workspace identity before inference and the full opt-in policy
context before selection or CE invocation. Missing, null or malformed inventories
fail with `POLICY_CONTEXT_INVALID` for every protocol. An inferred protocol from
valid inventory is retained in audits of subsequent policy-context failures.
CFN records the same effective classification in its own disposition audit.
There is no inference from UUID formatting, display names, `action_class` or
message direction. See the [complete resolution rules](../../enforcement/docs/proxy-audit-ingestion.md#protocol-and-destination-metadata).
Demo CE uses typed protocol/direction to classify A2A responses and evaluate
their delivery route. CFN also uses this metadata to select Management policy
assignments.
Optional `destination_id` (20) identifies an agent, model endpoint or MCP server.
CFN resolves it against deprecated `destination_agent_id` (3), requires a nonempty
destination and rejects conflicting nonempty aliases with INVALID_ARGUMENT.
CFN sends both names with the same value so existing CE binaries still work.
The current Demo and Template CEs read only `destination_id`; use them with the
current CFN. Cognition Store findings retain their API key `destination_agent_id`,
filled from the request's `destination_id`.

CFN always populates `application_id` (optional wire field 21) with the MAS's
declared Observe/SCOPE application identifier. When it is unset, empty or
whitespace-only, CFN uses the canonical MAS UUID from `mas_id`. Nonblank values
are forwarded verbatim. `mas_id` remains unchanged for CF routing and audits.
This default does not establish that telemetry uses the UUID; onboarding must
provide the existing application ID when it differs. The field is resolved from
Management's live MAS record, without a new Proxy request field. It is also
available in the expanded MAS read (`?metadata=true`) when configured; the
default legacy read is unchanged. Older CFNs may omit this wire field and older
CEs may ignore it. CEs choose how to use it for evidence queries.

Upgraded CFN always sends the presence-bearing `policy_selection` message (field
22), including on empty selections. It contains complete REST policy objects and
matched assignments/exceptions, with `matched`, `none` or `protocol_unresolved`
status. Legacy absence is distinct from an authoritative empty selection. See
[policy selection, limits and upgrade semantics](policy-selection.md).
