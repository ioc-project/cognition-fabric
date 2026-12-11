# Policy configuration

Management provides a workspace policy catalogue with global defaults and MAS-owned reusable agent
groups, assignments and scoped exceptions through REST. Migration-created
defaults are read-only; users can create custom allow/deny descriptions.

CFN selects current assignments by MAS, typed source/destination, protocol and
request/response direction, then attaches selected policies and matching
exceptions to CE requests. Unknown direction matches only `any` coverage.
In a compatible UI build, open **Policies** below **Cognition Engines** for workspace policies and global defaults. Open a MAS and its **Policies** tab (between Cognition Engines and Topology) for assignments, exceptions and agent groups. Assignment create/edit dialogs support Form and JSON modes using the same REST request body. Template CE logs receipt
without evaluating content; existing Demo CE rules remain CE-owned. Actual
policy decisions require a CE implementing the new selection contract.

The [REST contract and complete setup examples](https://github.com/ioc-project/cognition-fabric/blob/main/api/mgmt/docs/POLICIES.md)
cover the migration, catalogue CRUD, direct/group/any agent selectors, MCP
server UUIDs, request/response coverage, exceptions and dependency errors.
Direct agent selectors use the MAS inventory's `cf_agent_id` UUIDs; the assignment
reference lookup copies these UUIDs alongside readable names/runtime IDs.
GetDisposition and group membership/onboarding retain runtime agent IDs.
For source startup, use the
[local workflow](https://github.com/ioc-project/cognition-fabric/blob/main/dev/README.md);
the contract also links to a standalone Management setup using only public
PostgreSQL and locked dependencies.


Initial MAS create JSON can include `agent_policy_groups` with names and member
runtime agent IDs explicitly declared in the same request. The operation is
atomic; use the group API/Policies tab for later edits. Read the created UUIDs
through the group collection before referencing them in assignments. Assignment
JSON edits one root or exception request with existing UUIDs and the API's PUT
replacement semantics. The [UI workflow and source setup](https://github.com/ioc-project/cognition-fabric/blob/main/cf-ui/README.md#policies)
cover editing modes, read-only defaults, scope choices and independent saves.
