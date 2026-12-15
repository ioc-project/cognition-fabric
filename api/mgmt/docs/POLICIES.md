# Policy management REST contract

Management stores a workspace policy catalogue with global defaults and MAS-owned agent groups,
assignments and scoped exceptions through REST. CFN selects applicable assignments
and attaches their complete policy definitions to CE Evaluate requests. The [policy UI](../../../cf-ui/README.md#policies) manages the same resources; content evaluation belongs to the CE. Existing Demo CE
rules remain separate CE-owned configuration.

Policy-only CRUD updates resource metadata without changing the MAS `updated_at`,
CFN configuration or lifecycle notifications. Policy configuration is not
announced later when unrelated workspace configuration regenerates. Each enforcement request reads current policy configuration in the existing MAS
snapshot, without a cache or dependence on MAS timestamps.

## Start from a fresh clone

Install [Git](https://git-scm.com/downloads) and
[curl](https://curl.se/download.html), then clone the public repository:

```bash
git clone https://github.com/ioc-project/cognition-fabric.git
cd cognition-fabric
```

Follow the complete [standalone Management setup](../../../cf-mgmt/README.md#standalone-management-with-public-postgresql)
for uv 0.13.7, Python 3.11, Docker, locked dependencies, an isolated PostgreSQL 17
database, migrations, service startup and `/health` readiness. It needs no CE,
SCOPE credentials or running CFN. Those instructions explicitly disable dotenv
overrides and provide the database environment values. For the full source stack,
use the [local workflow](../../../dev/README.md) instead, including root `.env`
creation and its prerequisite/platform instructions. Windows users can run the
shell examples in WSL2 with [Docker Desktop integration](https://docs.docker.com/desktop/features/wsl/),
following the public tool guides.

Use a Management build containing migration `policy_management_0012`, following
`mas_application_id_0011`. Apply the migration before starting that build against
an existing database; normal source/image launchers perform the migration
preflight and upgrade. Back up existing data before schema maintenance. Do not
stamp an incompatible database or point destructive test fixtures at it.

From another terminal, with the service running on its documented default port:

```bash
export CF_API=http://127.0.0.1:9000/api
curl --fail http://127.0.0.1:9000/health
curl --fail "$CF_API/policies"
```

The catalogue initially contains two unassigned, read-only content definitions:

| Policy | Stable ID |
| --- | --- |
| Credentials | `6ed85c24-a550-4dc0-b97a-d72122e41c01` |
| Personal customer data | `6ed85c24-a550-4dc0-b97a-d72122e41c02` |

Only the migration seeds these definitions. Restarting Management neither
duplicates them nor overwrites deliberate maintenance changes. No sample MAS,
group, assignment or exception is created by the migration.

## Catalogue

| Method and path | Behavior |
| --- | --- |
| `GET /api/policies` | List active global defaults; add `workspace_id` to include that workspace’s definitions |
| `POST /api/policies?workspace_id={workspace_id}` | Create a workspace-owned custom definition; returns 201 and its complete representation |
| `GET /api/policies/{policy_id}` | Read a global default; supply `workspace_id` for a workspace definition |
| `PUT /api/policies/{policy_id}?workspace_id={workspace_id}` | Replace all editable fields |
| `DELETE /api/policies/{policy_id}?workspace_id={workspace_id}` | Soft-delete an unreferenced custom definition; returns 204 |

Use an accessible workspace and set `CF_WS_ID` to its ID. To create one, follow
the [workspace setup](#mas-configuration-and-agent-groups) below, then return here.
Reads include the selected workspace and globals; without `workspace_id`, reads
return only globals. Creates, updates and deletes require this query parameter.
The server sets ownership from this context; `workspace_id` is rejected in write
bodies and cannot be changed through policy updates. User APIs never create or
modify global policies, independently of the `readonly` flag.

```bash
curl --fail -H 'Content-Type: application/json' -X POST "$CF_API/policies?workspace_id=$CF_WS_ID" -d '{
  "schema_version":"1",
  "name":"Employee compensation",
  "description":"Individual employee compensation.",
  "extensions":{"example_category":"compensation"}
}'
```

Copy the returned `id` into `CF_POLICY_ID` for subsequent examples. The complete
read representation contains `id`, nullable `workspace_id`, `schema_version`, `name`, `description`,
`extensions`, `readonly`, `created_at`, `updated_at`, `created_by` and
`updated_by`. CF timestamps are UTC RFC 3339 strings ending in `Z`. This is also
the policy object used in CE transport; there is no second,
simplified policy body. Policies describe content; assignments declare the decision.
Management does not interpret descriptions or relate their meaning.

Only the four fields in the request above are editable. `schema_version`
defaults to `"1"`, `extensions` to `{}`; PUT also replaces omitted extensions
with `{}`. Name and nonblank description are required; descriptions are preserved exactly as supplied.
Top-level `effect` on a policy is rejected, including null. POST always creates
`readonly:false`. Supplying `readonly`, IDs, timestamps or creator/updater fields
in POST/PUT returns 422, even when the supplied flag is false. A valid mutation
of a read-only definition returns 409. It can still be assigned, including
under a separate exception assignment. No API for locking/unlocking definitions
is provided.

Extensions preserve accepted JSON values without semantic interpretation.
Numbers must be finite; integer values, including integral floats, must be
within ±9,007,199,254,740,991. Keys and all stored text must contain valid Unicode
scalar values without NUL. The full serialized read object is at most 16 KiB,
with at most 2,048 JSON value nodes and depth 16. The same limits apply to input
definitions; a write that would exceed the full read-object limit also returns
422. Name is 1–255 characters and description at most 8,192. These bounds prepare
for lossless JSON/Protobuf Struct transport; unsupported input is rejected rather
than rounded, truncated or silently removed.

Lists accept `limit=1..100` (default 100) and `offset>=0`, with deterministic ID
ordering. Responses contain `policies` and `total`; paginate until all desired
rows are read. Catalogue names need not be unique.

## MAS configuration and agent groups

Use an existing accessible workspace/MAS, or create a standalone example. The
CFN registration below supplies configuration ownership; it does not start a
CFN or establish a runtime enforcement path:

```bash
curl --fail -H 'Content-Type: application/json' -X POST "$CF_API/cognition-fabric-nodes/register" \
  -d '{"name":"Policy example CFN","ip_address":"127.0.0.1","port":8080,"cfn_config":{}}'
```

Copy its `id` into `CF_CFN_ID`, then create a workspace:

```bash
export CF_CFN_ID=replace-with-returned-cfn-id
curl --fail -H 'Content-Type: application/json' -X POST "$CF_API/workspaces/create" \
  -d "{\"name\":\"Policy examples\",\"cfn_id\":\"$CF_CFN_ID\"}"
export CF_WS_ID=replace-with-returned-workspace-id
curl --fail -H 'Content-Type: application/json' -X POST \
  "$CF_API/workspaces/$CF_WS_ID/multi-agentic-systems" -d '{
    "name":"Policy example MAS",
    "agents":[{"agent_id":"a"},{"agent_id":"b"}],
    "mcp_servers":[{"name":"documents","tools":[]}],
    "agent_policy_groups":[{"name":"Onboarded agents","members":["a","b"]}]
  }'
export CF_MAS_ID=replace-with-returned-mas-id
export CF_MAS_API="$CF_API/workspaces/$CF_WS_ID/multi-agentic-systems/$CF_MAS_ID"
curl --fail "$CF_MAS_API"
```

That final MAS GET exposes each agent's runtime `agent_id` and CF-generated
`cf_agent_id` UUID. Assignment agent selectors use `cf_agent_id`; group membership
and initial onboarding use case-sensitive runtime `agent_id` values. MCP selectors
use the server's `id`, not a tool name, server name or URL.

Initial MAS POST optionally accepts `agent_policy_groups`, as the create example
above shows. Entries use the same group write fields below. The list is limited
to 128 groups with unique names; omission or `[]` creates none, and `null` is
invalid. Members must reference explicit `agent_id` values declared in that same
request; IDs generated for omitted agent IDs cannot be pre-referenced. Group IDs
and metadata are server-generated. Invalid groups roll back the entire MAS create,
including inventories and CE associations. Group creation requires the same
permission and workspace ownership as the dedicated group API. Read their UUIDs
with `GET "$CF_MAS_API/agent-policy-groups"`, then reference them in assignments.
The minimal MAS create response and default MAS GET do not embed these groups.

This field is create-only: supplying it on MAS PUT returns 422. Update/delete
groups through their dedicated APIs. Policy definitions, assignments and exceptions
are configured separately and are not imported by MAS onboarding. An onboarded
group alone never assigns a policy. Use compatible Management/UI builds from this
revision; the UI's create JSON accepts and preserves this field through Form/JSON
switches. Confirm group readback when moving between source and image versions.

Agent group collection: `$CF_MAS_API/agent-policy-groups`. POST creates;
GET lists as `{groups,total}`. GET/PUT/DELETE `/{group_id}` read, replace or
delete one group. POST/PUT accept:

```json
{"name":"Researchers","description":"Reusable membership","members":["a","b"]}
```

All members must belong to this MAS. Duplicate members are rejected. Membership
is stored using immutable CF agent UUID references and returned as sorted
runtime IDs. An empty group is valid and matches no agents. Renaming a group or
agent display name preserves its identity. Group names are unique within a MAS.
A MAS supports up to 128 groups, each with up to 1,024 members; group description
and name limits match those of definitions. A read also includes group `id`,
`mas_id` and the four creation/update metadata fields. Lists use the same
pagination as the catalogue. Unknown extra fields are rejected on writes.

## Assignments and exceptions

Assignment collection: `$CF_MAS_API/policy-assignments`. POST creates;
GET lists as `{assignments,total}`. GET/PUT/DELETE `/{assignment_id}` read,
replace or delete. A MAS supports 128 assignments including exceptions.
An assignment directly selects one policy for a MAS scope; there is no separate
MAS policy-activation list.

```json
{
  "policy_id":"replace-with-CF_POLICY_ID",
  "effect":"deny",
  "protocol":"a2a",
  "source":{"type":"agent","cf_agent_id":"11111111-1111-4111-8111-111111111111"},
  "destination":{"type":"agent","cf_agent_id":"22222222-2222-4222-8222-222222222222"},
  "coverage":"any",
  "enabled":true,
  "exception_to_assignment_id":null
}
```

Replace the example agent UUIDs with the actual `cf_agent_id` values from the
MAS inventory and use the returned policy UUID. The same agent selector applies
to source, A2A destination and exceptions. Selectors using `agent_id`, invalid
UUIDs and references outside this MAS are rejected with 422. Assignment reads
return the same CF UUIDs. Group `members` and GetDisposition use runtime IDs.
Run compatible Management, CFN and UI builds for this selector contract.

A direct agent assignment does not create
a hidden group. To use several agents, reference a reusable group with
`{"type":"group","group_id":"<group UUID>"}`. To select all registered
same-type endpoints within this MAS, use `{"type":"any"}`. Arrays of agents
or groups on assignments are not supported.

Source permits agent/group/any. A2A destination permits agent/group/any; MCP
destination permits any or
`{"type":"mcp_server","mcp_server_id":"<server UUID>"}`. A group never contains
MCP servers. Selectors reject conflicting/extra fields and references to other
MAS records. To configure a whole MAS, create separate A2A and MCP assignments
with any source/destination. There is no cross-protocol wildcard or LLM scope.

Coverage is `any` (default), `request` or `response`; aliases such as `both` or
`delegation` and lists are rejected. Enabled is a JSON boolean, default true.
For A calling B, source=A/destination=B for both request and response. Response
coverage describes B's reply to A's invocation; a new B-to-A invocation has
source=B/destination=A. CFN applies only any-coverage roots and
exceptions when the Proxy supplies no usable direction. Request/response-scoped
assignments and exceptions, including denies, do not apply in that case.
CFN applies this scope on every enforcement request; see the runtime context section below.

For an exception, create another assignment referencing a root's ID in
`exception_to_assignment_id`. An exception's effective decision is always the
opposite of its parent. The decision belongs to the assignment, so the same
policy can be allowed in one scope and denied in another, including global
read-only definitions. A child can reference the same policy as its parent or
a different one; CF performs no content/wording relationship checks.

For example, assign a neutral “PII” definition as deny on A2A any→any. Add an
allow exception referencing a neutral “Names” definition from chat→any, and
another allow exception referencing the original “PII” definition from
moderator→HR. Resolve agent UUIDs from the actual MAS inventory first.

### Declaration rules

- Policies: name is 1–255 characters; description is required, at most 8192
  characters, with at least one non-whitespace character. Text is validated,
  stored and returned without trimming/normalization. Extensions are bounded
  opaque JSON; the complete read representation is at most 16 KiB. Group
  descriptions remain optional and may be empty. Read-only defaults reject
  changes/deletion with `readonly_policy`; referenced policies reject deletion
  with `policy_in_use` (both 409).
- Roots: `effect` is required as `allow` or `deny`; omitted and null are both
  rejected. Protocol and endpoint types follow the rules above. All endpoints,
  groups and parents must belong to this MAS; referenced policies must be active
  and visible in the MAS workspace or global. A MAS has at most 128 assignments,
  roots and children combined.
- Children: the parent must be a different root in the same MAS. Only one level
  is supported; a root with children cannot become an exception. Protocol must
  equal the parent's. Any parent coverage contains any/request/response; narrow
  parent coverage contains only itself. Source and destination must each be
  contained in the parent's selector. Parent any permits any protocol-legal
  selector; a non-any parent never permits child any, even when today's
  inventory is empty or contains only one agent.
- Agent/group containment compares sets of **CF agent UUIDs**, using current
  membership. A child set must be a subset of its parent's: parent agent A
  contains a child group [A], and an empty child group is valid and matches none.
  Parent group G contains agent B when B is a member. An MCP-server parent
  permits only the same server. Group membership still uses runtime IDs in its
  API, resolved through inventory; it never includes MCP servers.
- Assignment and membership writes revalidate scope atomically, including
  disabled children. Invalid parent narrowing or group membership changes are
  rejected without changing any resource. Referenced groups cannot be deleted;
  inventory removal retains the dependency guard. A root cannot be deleted
  until its exceptions are removed.
- A root decision may change: subsequent reads derive the opposite on every
  child without updating child rows or their metadata. Exceptions store NULL,
  while every response (create/update/get/list/enforcement context) includes
  their effective, nonnullable `effect`.

### Exception writes and JSON round-trips

An exception write accepts omitted/null `effect`, or the opposite of the
parent's current decision. Submitting the same decision as the parent returns
422 `invalid_policy_scope` with message
`An exception must have the opposite effect of its parent`.

GET → editable-field projection → PUT round-trips while the parent is unchanged.
Do not send IDs, MAS ID or creation/update metadata in PUT. If the parent flips
between GET and PUT, the old child literal is rejected under the rule above;
re-read and edit the current assignment. This is intentional stale-decision
protection, not a general version check. Clients that intentionally want to
derive from the current parent without checking a previous decision can omit
`effect` or send null on an exception. There is no root default.

## Errors and integrity

| HTTP | Meaning |
| --- | --- |
| 403 | Existing role rules deny the operation |
| 404 | Resource absent, wrong MAS/workspace or workspace inaccessible |
| 409 | Read-only definition (`readonly_policy`), referenced policy (`policy_in_use`), dependent assignment/group (`policy_configuration_in_use`) or database uniqueness/reference conflict (`policy_conflict`) |
| 422 | Invalid shape/server-owned field, unsupported JSON, selectors or exception containment (`invalid_policy_scope`), or inventory deletion with policy references (`dangling_references`) |

New policy/group/assignment route validation errors retain `type`, `loc` and
`msg` diagnostics, without reflecting raw `input` or exception context. Display
strings are bounded and safely encode invalid Unicode, so unsupported values
return a serializable 422 response rather than an error while encoding the
rejected input. MAS route validation errors use the same safe diagnostics and
also omit raw `input` and exception context.

Group/assignment access checks existing workspace ownership and MAS membership;
custom policy access uses the same workspace ownership check. Only defaults are global. Assignments may reference only globals or policies in their MAS’s workspace; guessed IDs from other workspaces are rejected. Workspaces with active custom policies cannot be deleted until those policies are removed. Admin roles can manage these resources;
viewers can read and guests have no grants. Existing deployment authentication
behavior is unchanged, including the built-in development administrator; this
feature does not establish a new tenant isolation or authentication system.

Agent removal/runtime-ID replacement and MCP removal/rename are checked before
destructive inventory sync/flush. MCP inventory sync is name-based, so renaming
a referenced server removes its old ID and is rejected. Errors have the form:

```json
{"detail":{"code":"dangling_references","message":"Remove or update the policy group/assignment references through their APIs first, then retry the inventory change. These references cannot be edited in the MAS payload.","references":[{"kind":"policy_assignment","assignment_id":"<UUID>","path":"source","agent_id":"a"}]}}
```

Remove/update group memberships and assignment references through their own APIs
first, then retry the MAS inventory update. Topology/native binding references
retain their existing same-MAS-payload cleanup rules. A failed operation rolls
back all accompanying mutations. Deleting a MAS atomically removes its groups,
members and assignments, including exceptions, while preserving policy definitions.

Policy/group/base-assignment deletion rejects existing dependencies, including
disabled assignments. Remove exception children before their parent. Shared
policy/group changes affect all references; mutation transactions serialize
same-MAS writes and protect policy reference creation against concurrent deletion.

## Verification handoff

With a disposable development setup, verify catalogue create/read/replace/delete,
read-only default protection, group membership and direct/group/any/MCP
assignments, all coverage choices, compatible exceptions, rejected group changes
that broaden a child beyond its parent, dependency errors and inventory rollback.
Inspect HTTP bodies with `curl -i` for the expected 4xx cases. For runtime acceptance, additionally verify CE receipt and the matching audit
identifiers/status, unknown-direction exclusions, live policy edits, empty and
unresolved envelopes, and pre-invocation failures for incompatible context.

The [Management test instructions](../../../cf-mgmt/README.md#standalone-management-with-public-postgresql)
provide isolated test settings; `tests/conftest.py` drops/recreates tables.
After selecting that disposable database, proposed checks from `cf-mgmt/` are
`uv run --locked pytest tests/test_policy_management.py tests/test_policy_migration.py -v`,
then the full Management suite, `bash scripts/lint.sh --check` and
`uv run --locked python scripts/generate_openapi_spec.py --check`.
From the repository root, schema consumers also need
`npm --prefix cf-ui run check:api`, `npm --prefix cf-ui test`,
`npm --prefix cf-ui run lint:check`, `(cd cf-ui && npx tsc --noEmit)` and
`npm --prefix cf-ui run build`, with the
[documented Node/dependency setup](../../../cf-ui/README.md).
The API generation commands are documented in the
[Management documentation index](../../../cf-mgmt/docs/README.md).

## Runtime context and CE delivery

`GET` the MAS with `?include_policy_context=true` to include the versioned,
coherent enforcement snapshot. Default responses omit `policy_context`. Context
contains all this MAS's assignments and only their referenced definitions and
groups, using the same REST read shapes. CFN requests it on every enforcement
read and filters by protocol, typed endpoints and direction, then attaches the
complete selected definitions and matching exceptions to EvaluateRequest.
See [matching, presence, audit, limits and upgrade semantics](../../ce/docs/policy-selection.md).
The context is limited to 16 MiB of compact UTF-8 JSON. Assignment and referenced
group writes return 422 `invalid_policy_scope` if they would exceed the context
budget; the entire write is rolled back. Capacity reserves the full 16 KiB
allowance for each distinct referenced policy so later definition edits remain
safe. Disabled assignments count toward this budget; unreferenced groups do not.
An invalid or oversized stored context returns a redacted operational error.


## Web UI and assignment JSON

After following the [UI source setup](../../../cf-ui/README.md#setup), open
**Policies** below **Cognition Engines** for workspace definition CRUD and global defaults. Defaults
are read-only but remain assignable. On a MAS, open **Policies** between Cognition
Engines and Topology. Assignments and scoped exceptions appear above reusable
agent groups. Group/assignment dialogs save independently of MAS metadata.

Assignment create/edit dialogs provide Form and JSON modes. Paste one
`PolicyAssignmentWrite` object (as in the assignment example above), using the
ID lookup/copy controls for the policy, CF agent UUIDs, groups, MCP servers and parent assignment.
The page supplies workspace/MAS and the assignment URL; omit server IDs and audit
metadata from the body. Direct agent selectors use `cf_agent_id` UUIDs; the
reference lookup shows readable agent names/runtime IDs while copying CF UUIDs. Both modes use
the same POST/PUT and retain failed drafts. Edit starts with all existing editable
fields; PUT replacement resets omitted coverage/enabled to defaults and an omitted
or null parent to a root. Only submit deliberate changes. JSON arrays/bulk imports
and policy definitions inside an assignment are not supported.
