# CFN policy selection

Management owns policy definitions, agent groups and assignments through the
[policy REST APIs](../../mgmt/docs/POLICIES.md). CFN selects their applicability;
the CE evaluates content. Policies are neutral content definitions; assignments
carry allow/deny decisions, and exceptions carry the opposite of their parent. No policy-result schema
is added: CE-owned diagnostics continue to use `EvaluateResponse.details`.

## Management snapshot and freshness

For every GetDisposition, CFN makes its existing MAS GET with
`include_policy_context=true`. Default reads omit `policy_context`. The opt-in
object has `schema_version: "1"`, `mas_id`, and arrays `policies`, `groups`,
`assignments`. Definitions are the complete `PolicyRead` REST objects, assignments
and groups retain their REST shapes. Only this MAS's assignments, referenced
definitions and referenced groups are included, without catalogue pagination.
Inventory and context share one read-only repeatable-read transaction. The next
request sees committed policy/group/assignment changes without a MAS timestamp
change, notification, cache invalidation or second Management call. An in-flight
request retains its own snapshot.

Missing context (including older Management), incompatible versions, malformed
inventory/configuration, dangling references and exceeded bounds are operational
errors before CE invocation. Validation applies even to LLM and unknown protocol
requests. CFN never substitutes an empty selection for such failures.

Context validation precedes CE eligibility checks, including for LLM requests.
If the context is missing or invalid and no CE is usable, `POLICY_CONTEXT_INVALID`
takes precedence. With valid context, the usual `NO_ASSOCIATED_CE`, `CE_DISABLED`
and `CE_OFFLINE` categories apply. Management read failures occur before either
check and retain their transport/error classification. Every case stops before
Evaluate and is audited as CE_NOT_INVOKED.

## Matching

The existing effective protocol includes A2A/MCP inference for an omitted/zero
Proxy protocol when the exact destination can be classified from MAS inventory.
An explicit known protocol wins; an unknown nonzero value stays unresolved.
Agent and MCP namespaces may overlap. An ambiguous destination prevents inference
and produces `protocol_unresolved`; explicit protocols still use their typed inventory.
Source must be a registered MAS agent. A2A destination must be a registered agent;
MCP destination must be a registered MCP server ID. `any` is bounded by these
inventories; unknown endpoints cannot match a wildcard. Agent groups are explicit
sets of runtime `agent_id` values in this snapshot; an empty group matches none.
Group endpoints match their cross product, without inventing agent lists on
assignments. Direct assignment selectors use `cf_agent_id` UUIDs. CFN resolves
these through the same snapshot's agent inventory to match runtime request IDs;
the two namespaces remain distinct even when a runtime ID looks like a UUID.
Every agent inventory row must have a unique runtime `agent_id` and canonical CF
UUID. Missing, malformed or duplicate identities invalidate the context. Incoming
GetDisposition and outgoing Evaluate endpoint metadata continue to use runtime IDs.
Management, CFN and UI must use compatible assignment-selector contracts;
`agent_id` assignment selectors are rejected rather than guessed or converted.

| Assignment coverage | Unknown direction | Request | Response |
| --- | --- | --- | --- |
| `any` | Match | Match | Match |
| `request` | Exclude | Match | Exclude |
| `response` | Exclude | Exclude | Match |

Source and destination are the initiating caller/callee in both phases: A calls B
is source A/destination B on request and response. Response data travels B to A;
CFN does not swap IDs. An independent B-initiated call is source B/destination A.
Missing/zero/unknown Proxy direction stays unknown. This can exclude a narrow
**deny** root or exception; CFN does not guess the phase or send narrow rules for
the CE to filter. An `any` root is retained when a narrow exception is excluded.

Enabled matching roots are ordered by assignment ID. Each carries only its
enabled matching direct exceptions, ordered the same way. Disabled parents
suppress children; children are never promoted to roots. Distinct assignments
referencing the same policy remain distinct. Nesting, cross-MAS references and
exceptions outside their parent's scope are invalid configuration. Parent/child
endpoint containment compares agent/group sets, permitting agent A with a
singleton [A] child group and empty child groups. A non-any parent never permits
child any, even if expanded sets happen to match today's inventory. Each root
must have allow/deny effect; each child must carry its parent's opposite. CFN
rejects missing/null/invalid assignment effects or a top-level `effect` on a
policy definition before selection, even for disabled/nonmatching assignments.

## CE envelope

`EvaluateRequest.policy_selection` is a presence-bearing message at field 22:

```json
{
  "schema_version": "1",
  "status": "matched",
  "policies": [
    {
      "assignment_id": "assignment UUID",
      "coverage": "any",
      "policy": {
        "schema_version": "1",
        "id": "policy UUID",
        "name": "PII",
        "description": "Personal customer data.",
        "readonly": false,
        "extensions": {},
        "created_at": "2026-12-08T00:00:00Z",
        "updated_at": "2026-12-08T00:00:00Z",
        "created_by": "admin",
        "updated_by": "admin",
        "workspace_id": "11111111-1111-4111-8111-111111111111"
      },
      "exceptions": [
        {
          "assignment_id": "exception assignment UUID",
          "coverage": "response",
          "effect": "allow",
          "policy": {
            "schema_version": "1",
            "id": "exception policy UUID",
            "name": "Names",
            "description": "Personal names.",
            "readonly": false,
            "extensions": {},
            "created_at": "2026-12-08T00:00:00Z",
            "updated_at": "2026-12-08T00:00:00Z",
            "created_by": "admin",
            "updated_by": "admin",
            "workspace_id": "11111111-1111-4111-8111-111111111111"
          },
          "exceptions": []
        }
      ],
      "effect": "deny"
    }
  ]
}
```

This is the JSON representation of the message, using original protobuf field
names. `PolicyApplication.effect` is string field 5 (`allow` or `deny`) on
every root and child. It is not a content evaluation result. `policy` is a Protobuf Struct preserving the entire REST representation,
including server fields and extension values. Object key order is irrelevant;
array order and JSON values are preserved. Exactly represented JSON numbers
compare numerically (`1` and `1.0` are equivalent). Existing policy write bounds
reject unsafe integers, nonfinite numbers and invalid text before storage.

Upgraded CFN always sends the envelope:

- `matched`: known A2A/MCP protocol and one or more matching roots.
- `none`, with empty policies: known A2A/MCP with no matches, or explicit LLM.
- `protocol_unresolved`, with empty policies: unknown/unspecified/uninferable protocol.

The latter two are authoritative empty selections, not invitations to load all
MAS policies. An **absent** envelope identifies legacy CFN; it is distinct from
an explicitly empty selection. Actual CASA handling of legacy absence requires
agreement with that CE. Wire compatibility with old bindings does not establish
that an old CE enforces the new policies. No capability negotiation is added.

## Limits, audit and upgrades

Per-MAS limits are 128 assignments (roots and exceptions combined), 128
groups, 1,024 members per group and 16 KiB per complete policy. Context is bounded
to 16 MiB and the whole opt-in Management response to 32 MiB. Management rejects
assignment and referenced-group writes that exceed its context budget, reserving
16 KiB for each distinct policy so subsequent definition edits remain within the
limit. See the [REST capacity rules](../../mgmt/docs/POLICIES.md#runtime-context-and-ce-delivery).
The fully prepared
EvaluateRequest must fit the 4 MiB default gRPC receive limit. Nothing is silently
truncated or partially delivered; oversized requests return ResourceExhausted.
This caps the entire prepared CE request at 4 MiB regardless of policy content,
including requests with no matches and large caller `extra` metadata that a
custom CE with a larger receive limit might previously have accepted.

CFN audit records `policy_selection` schema version, status and root/exception
assignment and policy IDs from the prepared CE request. Each application also
preserves its filtering `source`, `destination`, `protocol`, `coverage` and
effective `effect` from
the same validated Management snapshot. Agent selectors preserve `cf_agent_id`;
group selectors include `group_id` and
`group_name` at selection time. These fields survive later assignment/group edits
or deletion without a live Management lookup. Actual request `direction` remains
on the outer audit record; assignment `coverage` is `any`, `request` or `response`.
Policy bodies, extensions, group membership lists and definition history are
excluded. This bounded filtering snapshot has a separate 512 KiB budget for up to
128 assignments, including worst-case escaped selector/group labels. Failures
prevent CE invocation; fields are never silently truncated. CFN builds without
policy selection omit this optional audit envelope. Root flips affect new requests
and audits only; captured decisions are never rewritten from current configuration,
and no child row update is required. Existing CE_INVOKED/CE_NOT_INVOKED,
resource identity, success/error and Proxy-produced evidence semantics continue.
Template CE emits correlated receipt logs for these same selected identifiers and effective decisions
and distinguishes `legacy_absent`; it adds no policy evaluator. Demo CE rules
remain independent.

Upgrade Management first (including migration `policy_management_0012`), then
CFN. Default MAS and CE metadata
reads are unchanged. Upgrade the selected CE to consume the new envelope before
relying on policy enforcement. Selection uses REST-managed configuration; the UI
is optional. See [source setup](../../../dev/README.md),
[deployment](../../../deploy/README.md) and [binding generation](../../README.md).
Use compatible Management and UI contracts for initial group onboarding; older
Management builds may ignore the create field. Verify created groups through the
[MAS group collection](../../mgmt/docs/POLICIES.md#mas-configuration-and-agent-groups).
