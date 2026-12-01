# Relational database setup

Management uses the shared PostgreSQL-compatible database and Alembic migrations.
The shared Docker stack
provides PostgreSQL; `poetry install` in `cf-mgmt/` installs Alembic and the
Python database driver. Follow the [Management prerequisites](../../../../README.md#prerequisites)
and the [local workflow](../../../../../dev/README.md) to prepare root `.env`.

Run these commands from the monorepo root after installing the dependencies:

```bash
task infra:up
task run:cfn-mgmt
```

The Management launcher selects `cfn_mgmt_local` (or `LOCAL_CF_MGMT_DB`), checks
the migration graph, applies pending Alembic migrations, and starts the server.
Migration source is in [`cf-mgmt/alembic/`](../../../../alembic/).
The SQL files under [`migrations/`](migrations/) and
[`scripts/migrate.sh`](../../../../scripts/migrate.sh) are historical and are
not invoked by current startup or Tasks. Alembic is the only supported migration
source.

For manual SQL queries from the host, install a PostgreSQL client providing
`psql`. The `ioc-scale-db` container also provides `psql`, which you can run
through `docker exec` with your configured database name and user.
