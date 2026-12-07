# Onboard the NOA A2A MAS

Complete the [local setup](../../../dev/README.md#fresh-checkout)
first.

Paste [`noa-a2a-mas.json`](noa-a2a-mas.json) into JSON mode at
`/mas/create` in a workspace served by your CFN and save the MAS. Management
attaches auto-associated Cognition Engines such as the default Template CE.
For a manual association, switch to Form mode and select the CE before saving.
Check the saved MAS for the intended enabled, online CE.

## Match the MAS to its telemetry

CF assigns a UUID when a MAS is onboarded. To let a CE find that MAS's telemetry,
choose how the tracing SDK's `application_id` relates to the CF identity:

- **Trace under the CF identity:** onboard the MAS first, then initialize tracing
  with the returned UUID as its `application_id`. Leave the MAS's optional
  `application_id` field unset, or clear a previously configured value; CFN
  supplies the UUID to the CE.
- **Keep the tracing identity:** continue using the application's existing
  tracing `application_id` and save the same string in the MAS's `application_id`
  field during onboarding or a later update. CFN supplies that value to the CE.

The bundled NOA sample uses the second approach for its coordinator and agents.
Their [Observe initialization](../src/noa_trip_planner/observability.py) uses
`noa-trip-planner-mas`, so the declaration stores that value as `application_id`.
The MCP tool server separately uses `noa-trip-planner-mcp`; the MAS
`application_id` maps the coordinator/agent application.
`NOA_MAS_ID` instead holds the CF-assigned UUID for Proxy enforcement; setting
it does not change NOA's tracing application ID. The MAS `application_id` records
the relationship and does not reconfigure the tracing SDK.

For an existing MAS, edit `application_id` in Form or JSON after upgrading
Management through its normal startup migrations. Omitting it on update
preserves the value; clearing it restores the UUID fallback for CE requests.

## Configure NOA

Copy the MAS ID into `NOA_MAS_ID` and the ID of the declared MCP server
(`mcp_servers[0].id`) into `NOA_MCP_SERVER_ID` in the monorepo root `.env`.
The declaration includes the four networked agents, the model gateway
destination, and tools bound to the MCP server. The provided topology describes
the delegation, return, and tool relationships. The Proxy controller uses the
canonical IDs to generate routes when you run `task run:full-mas`.

The agent IDs are `moderator`, `schedule_agent`, `itinerary_agent`, and
`concierge_agent`, matching the application's roles. Compose service names such
as `noa-schedule-agent` still identify the workloads. The model gateway destination
remains `noa-llm`.

For an existing installation, run `task noa:down` before applying this ID change.
Edit the existing MAS in JSON mode, updating agent IDs and all topology references
together while retaining unrelated configuration and CE associations. Keep the
MCP server name `NOA tools` to preserve its UUID, and keep `NOA_MAS_ID` and
`NOA_MCP_SERVER_ID` unchanged. If you set `NOA_IDENTITY_FILE`, update its `agent_id`
values to match while keeping its `workload_ref` values unchanged.
If using Demo CE, update its policy's matching
agent IDs and restart that CE so it reloads the policy. Start NOA again with
`task run:full-mas`. Historical audits and traces retain their original IDs.

See the [local setup](../../../dev/README.md#noa-onboarding-and-proxy-mode)
for service startup and Demo CE policy configuration.
