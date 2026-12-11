# Database Migrations Guide

For a fresh checkout, complete the [public standalone Management setup](../README.md#standalone-management-with-public-postgresql)
first, including its connection variables and database readiness check. Run the
commands below from `cf-mgmt/`, with no component `.env`. Keep
`PYTHON_DOTENV_DISABLED=1` and export an empty `ALEMBIC_DB_URL` for the standalone
PostgreSQL target so an env-file loader cannot refill it:

```bash
export PYTHON_DOTENV_DISABLED=1
export ALEMBIC_DB_URL=
```

> **TL;DR** — Edit a model, run one command to generate the migration, commit it. Done.
> The migration applies automatically when the container restarts.

---

## 4 Commands You Need

```bash
task db-migrate-apply                          # Apply pending migrations to your local DB
task db-migrate-status                         # See what's applied and what's pending
task db-migrate-revision -- "your message"     # Generate a new migration from model changes
task db-migrate-downgrade                      # Undo the last migration
```

That's it. Everything else is automatic.

---

## Step-by-Step: Making a Schema Change

Here's the full workflow for adding a `foo` column to the `workspace` table.

### Step 1 — Edit the SQLAlchemy model

```python
# src/server/database/relational_db/models/workspace.py

from sqlalchemy import Column, String
# ... other imports ...

class Workspace(Base):
    __tablename__ = "workspace"

    id = Column(String(36), primary_key=True)
    name = Column(String(255), nullable=False)
    # ... other existing columns ...

    foo = Column(String(100), nullable=True)    # <-- ADD THIS LINE
```

### Step 2 — Make sure your local DB is running

```bash
# Complete the public standalone PostgreSQL setup linked above first.
docker exec "$CF_MGMT_DB_CONTAINER" pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"
```

### Step 3 — Generate the migration

```bash
task db-migrate-revision -- "add foo to workspace"
```

You'll see output like:
```
Detected added column 'workspace.foo'
Generating alembic/versions/c103410d7e70_add_foo_to_workspace.py ... done
```

### Step 4 — Open the generated file and review it

The file will be at `alembic/versions/<hash>_add_foo_to_workspace.py`.

**Important:** Autogenerate sometimes detects unrelated differences between models and the database. Delete anything that isn't your change. You should end up with:

```python
"""add foo to workspace"""
from alembic import op
import sqlalchemy as sa

revision = "c103410d7e70"
down_revision = "agent_identity_0008"  # use the actual previous revision


def upgrade() -> None:
    op.add_column("workspace", sa.Column("foo", sa.String(100), nullable=True))


def downgrade() -> None:
    op.drop_column("workspace", "foo")
```

### Step 5 — Apply it locally to test

```bash
task db-migrate-apply
```

Output:
```
Running upgrade agent_identity_0008 -> c103410d7e70, add foo to workspace
```

### Step 6 — Verify it worked

```bash
task db-migrate-status
```

### Step 7 — Commit and push

```bash
git add src/server/database/relational_db/models/workspace.py
git add alembic/versions/c103410d7e70_add_foo_to_workspace.py
git commit -m "feat: add foo column to workspace"
git push
```

### Step 8 — Deploy

When the new image deploys, the container runs `alembic upgrade head` on startup. It detects the pending migration, applies it, and the app starts. The database stays up the entire time — zero downtime.

---

## What Happens on Deploy (Automatically)

```
Container starts
    │
    ▼
docker-entrypoint.sh runs:
    │
    │  1. alembic upgrade head
    │     └─ Checks current DB revision (e.g., 0008)
    │     └─ Sees new migration (e.g., c103410d7e70)
    │     └─ Applies it in a single transaction
    │     └─ Updates alembic_version table
    │
    │  2. Seed data (if populate_software.sql exists)
    │
    │  3. uvicorn starts
    ▼
App is serving traffic
```

**If the pod crashes during step 1:** PostgreSQL rolls back the transaction. Nothing was applied. Next restart retries cleanly.

**If the DB is already up to date:** `alembic upgrade head` does nothing (prints "No pending migrations") and the app starts immediately.

---

## Rolling Back a Bad Migration

### Undo the last migration

```bash
task db-migrate-downgrade
```

This runs the `downgrade()` function from the most recent migration (e.g., drops the column you just added).

Key-changing migrations can require additional cutover steps or refuse a downgrade;
see the agent identity migration below before rolling back `agent_identity_0008`.

### Undo multiple migrations

```bash
# Go back to revision 0006
PYTHONPATH=src uv run --locked alembic downgrade 0006
```

---

## Agent storage identity (agent_identity_0008)

`cf_agent_id` is a CF-generated UUID primary key. `agent_id` keeps its existing
runtime value and becomes unique within `(mas_id, agent_id)`. The same runtime
ID can therefore be registered in different MAS records. Display-name uniqueness
within a MAS remains unchanged, and renaming an agent keeps its CF UUID.

The revision follows `0007` and lives in `0008_agent_storage_identity.py`. Its
identifier deliberately differs from `0008`: older Docker entrypoints used that
ambiguous marker without running this migration. Both Alembic and the local
lineage preflight must reject such a marker rather than resolve it as a prefix
of the new revision. The new entrypoint refuses automatic legacy stamping; an
unversioned legacy database needs explicit schema/history reconciliation first.

The migration adds/backfills the UUID, then replaces the key in one PostgreSQL
transaction. It preserves all legacy runtime IDs (including previously generated
UUID strings), agent content/timestamps, MAS timestamps, CE associations and saved
CFN config/version values. Backfill does not regenerate config or produce a
migration-only `mas.updated` hint. Management reads expose the new UUID; CFN's
existing MAS-details representation is unchanged in this stage.

### Cutover

1. Back up the target database and record the current agent/runtime-ID mapping.
   Inspect any custom foreign keys to `agent.agent_id`; `agent_identity_0008` rejects those
   references rather than dropping or rewriting them.
2. Stop every old Management writer using that database. The database itself
   stays running. Old writers assume globally unique runtime IDs and must not
   overlap the new writer once MAS-scoped duplicates are possible.
3. Apply `agent_identity_0008` using the normal migration entrypoint for the new Management
   build, then start that build. In the CFN local source workflow, the normal
   `task run:cfn-mgmt` start performs the existing Alembic lineage preflight and
   applies pending migrations. Confirm that it targets the intended local
   database before starting it.
4. Keep the source/image lineage preflight enabled when switching implementations.
   An old published Management image may not recognize `agent_identity_0008`; use a compatible
   build or a separate `LOCAL_CF_MGMT_DB`, as described in the
   [CF local workflow](../../dev/README.md).
   Do not stamp, reset, or automatically downgrade the shared database to bypass
   a preflight rejection.

The new key is output-only in MAS create/update APIs. Those requests continue to
identify agents by the MAS URL and runtime `agent_id`; supplying a `cf_agent_id`
does not select or rename an agent record there. Omitting `agent_id` keeps the
existing generated-ID behavior. Policy assignment selectors reference this key
as input through their dedicated APIs; see the
[policy assignment contract](../../api/mgmt/docs/POLICIES.md#assignments-and-exceptions).
There are no CE protobuf or NOA changes in this agent-storage migration stage.

### Manual verification

Use the Management Swagger UI or API in the target workspace:

1. Create MAS A with an unnamed agent using
   `{"agent_id": "shared-runtime", "config": {"opaque": {"keep": true}}}`.
   Read it back and record its `cf_agent_id`.
2. Create MAS B with the same runtime ID. Its `cf_agent_id` must differ. Duplicate
   runtime IDs within a single create/update request must return 422.
3. Open MAS A in the Web UI, edit an unrelated field and save. The unnamed agent,
   runtime ID, opaque config and CF UUID must survive. Giving the agent a display
   name must preserve that same CF UUID.
4. Explicitly remove the agent row from MAS A and save. MAS B's agent must remain
   unchanged. Existing CE associations and unrelated configuration must survive
   the preceding edits.
5. Compare pre/post-backfill MAS `updated_at`, saved snapshot `last_updated_on`
   and CFN config versions before making ordinary content changes: the key
   migration alone must not advance them. Normal user edits still update
   freshness/config as before.

### Rollback boundary

Downgrade to `0007` is an explicit maintenance operation, never an automatic
fallback. Stop Management writers first. It is refused if runtime IDs repeat
across MAS records or if foreign keys reference `agent.cf_agent_id`. Reconcile
such references deliberately; the migration never renames IDs or deletes agents
to force an old global key to fit.

A successful downgrade removes the CF UUID column and its mapping. Even without
database foreign keys, callers may already have recorded these UUIDs; preserve a
backup and account for those references before choosing downgrade. Re-upgrading
after a downgrade generates new CF UUIDs. A failed upgrade/downgrade rolls back
without leaving a partially changed key.

---

## Common Recipes

### Add a nullable column

```python
def upgrade():
    op.add_column("workspace", sa.Column("icon", sa.String(255), nullable=True))

def downgrade():
    op.drop_column("workspace", "icon")
```

### Add a required column (NOT NULL with default)

```python
def upgrade():
    op.add_column("workspace", sa.Column("status", sa.String(50), nullable=False, server_default="active"))

def downgrade():
    op.drop_column("workspace", "status")
```

### Create a new table

```python
def upgrade():
    op.create_table(
        "tag",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspace.id"), nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
    )
    op.create_index("idx_tag_workspace_id", "tag", ["workspace_id"])

def downgrade():
    op.drop_index("idx_tag_workspace_id", table_name="tag")
    op.drop_table("tag")
```

### Add an index

```python
def upgrade():
    op.create_index("idx_audit_created_at", "audit", ["created_at"])

def downgrade():
    op.drop_index("idx_audit_created_at", table_name="audit")
```

### Rename a column

```python
def upgrade():
    op.alter_column("workspace", "config", new_column_name="settings")

def downgrade():
    op.alter_column("workspace", "settings", new_column_name="config")
```

### Run raw SQL

```python
def upgrade():
    op.execute("UPDATE workspace SET status = 'active' WHERE status IS NULL")
```

---

## Rules to Follow

1. **Always review autogenerated migrations.** Delete anything that isn't your intended change.
2. **Always write a `downgrade()`.** It should exactly reverse the `upgrade()`.
3. **Never edit a migration that's already been deployed.** Create a new migration instead.
4. **One logical change per migration.** "Add icon column" is one migration. "Add icon + rename config + create tag table" should be 2-3 separate migrations.
5. **Test locally before pushing.** Run `task db-migrate-apply` and verify with `task db-migrate-status`.

---

## Troubleshooting

| You see this | Do this |
|---|---|
| `Target database is not up to date` | `task db-migrate-apply` |
| `Multiple heads detected` | Two people created migrations from same parent. Run: `PYTHONPATH=src uv run --locked alembic merge heads -m "merge"` |
| `relation "X" already exists` | Your migration is missing `IF NOT EXISTS`, or DB is ahead of Alembic's tracking. Check with `task db-migrate-status` |
| Pod crashed mid-migration | Nothing to do. PostgreSQL auto-rolled-back. Next restart retries. |
| Need to check what revision the DB is on | `task db-migrate-status` (locally) or check `alembic_version` table in the DB |

---

## Environment Variables

Alembic reads the same env vars as the app (loaded from `.env` locally):

| Variable | Default | Used for |
|----------|---------|----------|
| `POSTGRES_HOST` | `localhost` | Where the DB is |
| `POSTGRES_PORT` | `5432` | DB port (use `5456` locally since docker maps to that) |
| `POSTGRES_USER` | `postgresUser` | DB credentials |
| `POSTGRES_PASSWORD` | `postgresPW` | DB credentials |
| `POSTGRES_DB` | `cfn_mgmt` | Which database to migrate |

---

## File Layout

```
project root/
├── alembic.ini                          # Points to alembic/ directory
├── alembic/
│   ├── env.py                           # Connects to DB, imports all models
│   ├── script.py.mako                   # Template for new migration files
│   └── versions/                        # All migration files live here
│       ├── 0001_consolidated_schema.py
│       ├── 0002_add_workspace_scoped_agents_and_policies.py
│       ├── ...
│       └── 0008_add_description_to_memory_provider.py
└── src/server/database/relational_db/
    └── models/                          # SQLAlchemy models (source of truth)
        ├── __init__.py                  # Base = declarative_base()
        ├── workspace.py
        ├── user.py
        └── ...
```

## UTC timestamps (`utc_timestamps_0010`)

Management startup applies this revision with the rest of the Alembic history.
It gives the 19 CF-owned timestamp columns in `agent`, `mcp_server`, `mcp_tool`,
`multi_agentic_system`, `workspace`, `user` and `cognition_fabric_node` the
`timestamptz` type. Database sessions use UTC; CF-owned HTTP timestamps use
RFC 3339 UTC `Z`, with fractional seconds allowed.

CE-supplied timestamps and opaque evidence retain their existing capture rules.
See the [timestamp contract](../../docs/specs/utc-timestamps.md) for timestamp
ownership, API formatting and UI display.

## MAS application ID

Revision `mas_application_id_0011` follows `utc_timestamps_0010` and adds one
nullable Text `application_id` column to `multi_agentic_system`. Existing rows
remain unset; IDs, configuration and timestamps are preserved. Apply it through
normal Management startup or, after the [public standalone setup](../README.md#standalone-management-with-public-postgresql),
run `uv run --locked alembic upgrade head` with the connection settings above.
Upgrade Management before submitting the field or starting code that reads it.

The optional value stores the application's existing Observe/SCOPE identifier.
CFN fills CE Evaluate `application_id` from it, falling back to the MAS UUID
when unset or blank. No agent or MCP telemetry columns are added. Downgrading
this revision removes only the application ID column and its values.

## Policy configuration (`policy_management_0012`)

This revision follows `mas_application_id_0011`. It creates the `policy`
catalogue with nullable `workspace_id` ownership (NULL means global) and MAS-owned `agent_policy_group`, `agent_policy_group_member` and
`policy_assignment` tables. Composite references keep membership, selectors and
exception parents within one MAS. New composite uniqueness constraints on
`agent(mas_id, cf_agent_id)` and `mcp_server(mas_id, id)` support these references
without changing existing identities or inventory content.

The migration seeds two stable-ID, global (`workspace_id = NULL`), read-only content definitions: Credentials and
Personal customer data. It creates no assignments or groups. Later startup
upgrades do not duplicate or overwrite definitions. Management alone stores
and manages this configuration. CFN reads versioned policy context from the
existing MAS GET and attaches selected policies to CE requests; this runtime
path requires no additional migration. Initial group onboarding and the policy UI reuse these tables without another migration. The
[policy REST guide](../../api/mgmt/docs/POLICIES.md) documents exact IDs, validation,
dependency cleanup and API examples.

Use the [standalone setup](../README.md#standalone-management-with-public-postgresql)
for a fresh public PostgreSQL environment, or the normal source/image migration
entrypoint for an existing compatible database. From `cf-mgmt/`, with the
intended connection settings, `uv run --locked alembic upgrade head` applies the
revision and `uv run --locked alembic current` reports it. Do not execute those
commands against an unintended database or stamp history to bypass a mismatch.
Upgrade the schema before running code that queries these tables.

An explicit downgrade to `mas_application_id_0011` drops all policy definitions,
groups, memberships and assignments, then removes only the two new composite
uniqueness constraints. It preserves inventory, MAS and workspace data. Back up
policy configuration and stop incompatible writers before choosing that
destructive maintenance operation; it is never an automatic rollback/fallback.
