# MAS onboarding metadata

Stage 3 adds optional metadata to the existing workspace MAS create/update APIs.
The request contract and response models are generated in
[OpenAPI](../openapi/openapi.json). The cross-service contract, examples and UI/CE
behavior are documented in [CFN D6](../../../docs/discussions/0006-mas-onboarding-metadata.md).

Apply the normal Alembic upgrade to `mas_metadata_0009` before running new writers.
It adds nullable columns to MAS, agent and MCP tool records, with no data
backfill, timestamp rewrite, ID change or config regeneration. Legacy records
keep new metadata absent. Downgrading this revision removes the new metadata;
existing legacy columns are preserved. The earlier agent-identity downgrade
restrictions still apply separately.

Writes never fetch external documents or contact SCOPE. Inline documents preserve
content/extensions and record a server collection time/content hash. URL and
Directory references remain unresolved. Caller verification assertions remain
claims. New lists distinguish omission (retain) from `[]` (clear) and reject null;
nullable metadata scalars use null to clear.

MAS onboarding also accepts an optional string `application_id`, the existing
Observe/SCOPE application identifier (for example `noa-trip-planner-mas`). It is
independent of CF's canonical MAS UUID and has no uniqueness or UUID requirement.
Omitting it on update preserves the value; `null` clears it and empty strings
are retained. Reads omit null values. CFN always sends `application_id` to the
CE's Evaluate request, using the MAS UUID when the stored value is unset, empty
or whitespace-only. Nonblank values are passed exactly as stored. This fallback
does not discover or rename telemetry; declare the application's existing ID
when it differs from the MAS UUID. Apply migration `mas_application_id_0011`
through normal [Management startup/Alembic setup](../../../cf-mgmt/docs/DATABASE_MIGRATIONS.md#mas-application-id)
before using this field.

Re-sending or reordering unchanged documents/descriptions retains their
`collected_at`. Caller content, references, format/version, provenance and
extensions identify a snapshot; meaningful changes receive a new collection time.

Semantic integrity is enforced in Management for every caller. Final-state
validation includes retained graphs/bindings when inventories are replaced.
Dangling references return structured 422 details and roll back the entire
transaction, including CE associations and timestamps. Schema validation returns
the usual list-shaped FastAPI detail.

MAS mutations acquire shared CFN scope, then the MAS parent lock, before reading
retained inventories. CE registration holds CFN scope exclusively before its
claim/carry-forward work. Multi-MAS carry-forward locks parent IDs in order.
Independent MAS writes share CFN scope and can run concurrently. Association and
override helpers use the caller's session; config generation occurs after commit.
Routine probe results do not touch MAS freshness.
Automatic CE attachment logs and skips inactive CFNs; explicitly requested
associations still validate CFN activity and roll back on failure.

MAS GET uses a per-request read-only `REPEATABLE READ` transaction. Parent data,
inventories, graphs and CE associations come from one committed snapshot without
row-locking readers against concurrent onboarding writes. Read-only/isolation
options are reset when that connection returns to the pool.

The legacy MCP catalogue remains name-based. Omitting the server list retains
it; omitted/empty tools within a supplied server remove that server's tools.
Full definitions are authoritative, and runtime bindings resolve to those native
snapshots. Editing legacy fields preserves unknown rich fields and the original
source snapshot, marking effective provenance as derived. Conflicting explicit
legacy/full/bound definitions are rejected.
On UI writes, tool provenance is reduced to caller `claims`, or omitted when no
claims exist. Server hashes, collection times and derived state are never copied
into caller claims. Document provenance remains an opaque caller object.

Tests use disposable PostgreSQL. `tests/conftest.py` recreates tables: do not run
it against a live database. Disable dotenv overrides and provide isolated test
credentials (`PYTHON_DOTENV_DISABLED=1`, `POSTGRES_*`) when testing locally.


## Initial agent policy groups

MAS POST accepts optional `agent_policy_groups`, for example inside a full create
request containing agents with explicit `agent_id` values `a` and `b`:

```json
{"agent_policy_groups":[{"name":"Team","description":"Shared team","members":["a","b"]}]}
```

This creates reusable MAS groups in the same transaction as the inventory and CE
associations. Omission/`[]` creates none; `null`, duplicate names/members, invalid
member references and more than 128 groups return 422 and create no partial MAS.
Members need explicit runtime agent IDs declared in the same request; callers
cannot pre-reference generated IDs. The existing group permission/ownership rules
apply. Read server-generated group UUIDs through the MAS group collection.
The default MAS read and minimal create response stay the same.

The field is create-only and explicitly rejected on MAS PUT. Manage existing
groups and assignments through the [policy APIs](POLICIES.md); no policy definition,
assignment or exception is imported by onboarding. Policy configuration requires
migration `policy_management_0012`. The [full public policy setup/example](POLICIES.md#mas-configuration-and-agent-groups)
includes a complete curl create request and group readback; see the
[UI guide](../../../cf-ui/README.md#policies) for Form/JSON editing.
