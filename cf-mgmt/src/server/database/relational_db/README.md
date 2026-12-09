# Management relational database

Management uses PostgreSQL 17 and Alembic. Start with the
[public standalone setup](../../../../README.md#standalone-management-with-public-postgresql)
for the tested uv installation, public PostgreSQL container, explicit connection
variables, readiness check, source startup, isolated `ioc_test` database and cleanup.
The [shared local workflow](../../../../../dev/README.md) also supports the full stack.

Run commands below from `cf-mgmt/` after that setup, with no component `.env`:

```bash
PYTHON_DOTENV_DISABLED=1 ALEMBIC_DB_URL= uv run --locked alembic upgrade head
PYTHON_DOTENV_DISABLED=1 ALEMBIC_DB_URL= uv run --locked alembic current
PYTHON_DOTENV_DISABLED=1 ALEMBIC_DB_URL= uv run --locked alembic history --verbose
```

To author a migration after changing the SQLAlchemy models:

```bash
PYTHON_DOTENV_DISABLED=1 ALEMBIC_DB_URL= uv run --locked alembic revision --autogenerate -m "describe the change"
```

Review generated migrations before applying them. See the
[migration guide](../../../../docs/DATABASE_MIGRATIONS.md) for the workflow and existing cutovers.

Optional development seed data can be loaded with the PostgreSQL client tools:

```bash
PGPASSWORD="$POSTGRES_PASSWORD" psql --host="$POSTGRES_HOST" --port="$POSTGRES_PORT" \
  --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" \
  --file=src/server/database/relational_db/scripts/populate_software.sql
```

The Management image runs Alembic and this seed step through its entrypoint.

## Shared stack

After the [shared prerequisites](../../../../../dev/README.md#layout-and-prerequisites)
and root `.env` are configured, run from the monorepo root:

```bash
task infra:up
task run:cfn-mgmt
```

The launcher selects `cfn_mgmt_local` (or `LOCAL_CF_MGMT_DB`), checks the migration
graph, applies pending Alembic migrations through uv, and starts the server.
Migration source is in [`cf-mgmt/alembic/`](../../../../alembic/).
Historical SQL migrations under [`migrations/`](migrations/) and
[`scripts/migrate.sh`](../../../../scripts/migrate.sh) are not invoked by startup
or Tasks. Alembic is the only supported migration source.
