# Policy configuration

Management provides a CF-wide policy catalogue and MAS-owned reusable agent
groups, assignments and scoped exceptions through REST. Migration-created
defaults are read-only; users can create custom allow/deny descriptions.

CFN selects current assignments by MAS, typed source/destination, protocol and
request/response direction, then attaches selected policies and matching
exceptions to CE requests. Unknown direction matches only `any` coverage.
Policy screens remain deferred; use the REST APIs. Template CE logs receipt
without evaluating content; existing Demo CE rules remain CE-owned. Actual
policy decisions require a CE implementing the new selection contract.

The [REST contract and complete setup examples](https://github.com/ioc-project/cognition-fabric/blob/main/api/mgmt/docs/POLICIES.md)
cover the migration, catalogue CRUD, direct/group/any agent selectors, MCP
server UUIDs, request/response coverage, exceptions and dependency errors.
For source startup, use the
[local workflow](https://github.com/ioc-project/cognition-fabric/blob/main/dev/README.md);
the contract also links to a standalone Management setup using only public
PostgreSQL and locked dependencies.
