# Management documentation

The canonical Management API schema is
[`api/mgmt/openapi/openapi.json`](../../api/mgmt/openapi/openapi.json).
It retains the existing OpenAPI 3.0.0 export format. Internal CFN registration,
heartbeat and CE synchronization operations carry `x-internal` and `x-callers`
annotations in this documentation artifact.

From `cf-mgmt/`, run `uv run --locked python scripts/generate_openapi_spec.py`
to regenerate it and add `--check` to compare without changing files. Generation imports
route definitions without starting the application lifespan, loading private
`.env` settings, or connecting to a running service. Runtime documentation remains
at `/api/docs`, `/redoc`, and `/api/openapi.json` on Management's HTTP listener.

The [MAS onboarding contract](../../api/mgmt/docs/MAS_METADATA.md) describes rich
snapshots and atomic validation. The [database migrations guide](DATABASE_MIGRATIONS.md)
covers schema authoring and automatic migration application at startup.

The [policy management contract](../../api/mgmt/docs/POLICIES.md) covers workspace policy definitions, global defaults,
MAS agent groups, assignments/exceptions, errors and standalone examples.
CFN reads the opt-in policy context on each enforcement request. The
[policy UI](../../cf-ui/README.md#policies) and initial MAS group onboarding use the same group/assignment resources; see the policy contract for filtering, freshness and upgrade behavior.
After schema generation, regenerate the UI companion from the repository root
with `npm --prefix cf-ui run generate:api`; it uses the committed OpenAPI file,
not a running service. Install the [UI dependencies](../../cf-ui/README.md) first.

See [the root contribution guide](../../CONTRIBUTING.md) for project-wide checks.
