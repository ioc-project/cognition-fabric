# Policy configuration

Management provides a CF-wide policy catalogue and MAS-owned reusable agent
groups, assignments and scoped exceptions through REST. Migration-created
defaults are read-only; users can create custom allow/deny descriptions.

This delivery manages configuration only. Policy screens and attachment of
selected policies to CE evaluation requests are follow-up work. Saving an
assignment does not yet change enforcement results, and existing Demo CE rules
remain separate CE-owned configuration.

The [REST contract and complete setup examples](https://github.com/ioc-project/cognition-fabric/blob/main/api/mgmt/docs/POLICIES.md)
cover the migration, catalogue CRUD, direct/group/any agent selectors, MCP
server UUIDs, request/response coverage, exceptions and dependency errors.
For source startup, use the
[local workflow](https://github.com/ioc-project/cognition-fabric/blob/main/dev/README.md);
the contract also links to a standalone Management setup using only public
PostgreSQL and locked dependencies.
