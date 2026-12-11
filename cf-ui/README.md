# Internet of Cognition (IOC) - Cognition Fabric Node (CFN) Management UI

Cognition Fabric Node Management UI Service.

## Tech Stack

- **Next.js 16.2.6** - React framework with App Router
- **TypeScript** - Type safety
- **shadcn/ui** - UI components built on Radix UI
- **Tailwind CSS 4** - Styling
- **SWR** - Data fetching and caching by Vercel
- **Zustand** - State management

## Setup

### Prerequisites

- [Node.js](https://nodejs.org/en/download) >= 20.9.0 (Node 20 is the repository default in `.nvmrc`)
- npm compatible with your Node.js version
- [Git](https://git-scm.com/downloads)
- OpenSSL for generating `NEXTAUTH_SECRET`
- Task v3 and Docker with Compose 2.24.4+ for the shared local workflow
- On Windows, run shell examples in WSL2; use the platform notes in the [Management setup](../cf-mgmt/README.md#prerequisites) for Docker/PostgreSQL.

Follow the [shared prerequisite guide](../dev/README.md#layout-and-prerequisites)
for host-tool setup. `npm ci` installs the UI's lint, formatting, type-check and
test dependencies.

## Development

Use the repository root's [`.env.example`](../.env.example). Its Management UI
section contains authentication and audit display settings. Follow the
[local workflow](../dev/README.md) for infrastructure and Management startup.

From a fresh machine, install the prerequisites, then clone and create root `.env`:

```bash
git clone https://github.com/ioc-project/cognition-fabric.git
cd cognition-fabric
cp .env.example .env
```

Generate a `NEXTAUTH_SECRET` and put it in root `.env`:

```bash
openssl rand -base64 32
```

Use the Node version in [`.nvmrc`](.nvmrc). From the repository root, install
the locked dependencies:

```bash
npm --prefix cf-ui ci
```

For policy CRUD without the full stack, use the public PostgreSQL [standalone Management setup](../cf-mgmt/README.md#standalone-management-with-public-postgresql) instead. Verify `http://localhost:9000/health`. For MAS screens, register a CFN record and create a workspace using the [policy setup examples](../api/mgmt/docs/POLICIES.md#mas-configuration-and-agent-groups), naming the workspace `Default Workspace` for the current UI shortcut. No running CE is needed for configuration; enforcement verification uses the full local workflow.

Once Management is ready, run the development server from the repository root:

```bash
task run:cf-ui
```

Open [http://localhost:9001](http://localhost:9001)

### Management URLs

The UI talks to Management from two places. They are separate env vars:

| Who | Env | Typical value |
|---|---|---|
| Next.js server and NextAuth (in the UI process) | `CFN_UI_API_BASE_URL` | Compose: `http://ioc-scale-cf-mgmt-svc:9000`. Helm: `http://cf-mgmt:9000`. |
| Browser | `NEXT_PUBLIC_CFN_UI_API_BASE_URL` | `http://localhost:9000` (host port-forward or Compose published port). Never in-cluster DNS. |

`GET /api/config` is how the browser learns its URL. `apiBaseUrl` in that
response is sourced only from `NEXT_PUBLIC_CFN_UI_API_BASE_URL`. Do not fall
back to `CFN_UI_API_BASE_URL`: that address works inside the pod and is
unreachable from the laptop. Helm values for the same split are
`mgmt.internalUrl` and `mgmt.publicUrl` in
[`deploy/helm/README.md`](../deploy/helm/README.md).

### Timestamp display

CF API timestamps identify UTC instants. The UI accepts RFC 3339 timestamps with
an explicit `Z` or numeric offset and displays absolute dates in UTC, labelled
with the timezone. Shared formatters also accept an explicit display timezone;
relative times and sorting use the same instant in every browser timezone.
Missing, malformed or timezone-less API values show the existing placeholders.
Raw metadata and audit JSON remain unchanged.

### Audit panel refresh

The Group by Trace ID switch beside the panel description resets to off every
time the panel opens, showing a
global newest-first event list with a copyable Trace ID column. Flat timestamps use
MM/dd/YY HH:mm:ss in UTC; grouped mode uses MM/dd/YYYY HH:mm:ss. Filters, pagination
and expanded JSON are preserved when switching modes.
If a recorded CE name is unavailable, the CE column shows its shortened, copyable
stored CE ID; N/A means neither is available.

Set `CFN_UI_AUDIT_REFRESH_INTERVAL_SECONDS=30` in root `.env` to configure audit
auto-refresh (default: 30 seconds; `0` disables it). Use a nonnegative whole number
of seconds; invalid values fall back to 30. Restart the UI and reload the browser
page after changing it.

The open audit panel refreshes all loaded pages while the browser tab is visible
and online. It preserves pagination depth and expanded item state; trace summaries
update with the returned records. Closing the panel stops polling.
Refresh and Load more failures keep previously loaded data visible, with an inline
failure note and Retry control. Automatic retries are indicated only when enabled.
Retrying an unfinished page does not request an extra page. A successful empty
page is also retained; the full error screen is used only before any page loads.

When an automatic refresh finds a new item, its trace header pulses in grouped mode;
in flat mode, only the new event row pulses. Both use
`CFN_UI_AUDIT_FLASH_DURATION_SECONDS` (default: 60 seconds; `0` disables the cue).
Set it alongside the refresh interval and restart the UI, then reload the browser.
Several trace headers or new rows can pulse at once, each with its own deadline.
Another new item restarts that trace's duration. Collapsed groups keep flashing
in their header. Switching grouping preserves the remaining cue durations.
The duration starts when refreshed rows become visible, including after a failed
refresh recovers.
Initial loading, filter changes and Load more do not trigger the cue. Reduced-motion
preferences use a steady highlight for the same period. This indicates incoming
audit items, without implying that a trace has opened or closed.

### Docker

To run the published UI image against the local stack, use the root task:

```bash
task run:cf-ui:image
```

This task reads authentication settings from root `.env`. The container still
needs both Management URLs above (`CFN_UI_API_BASE_URL` to reach Management,
`NEXT_PUBLIC_CFN_UI_API_BASE_URL` for the browser). Audit refresh and flash
settings above apply to the source UI; the image task uses the selected
image's defaults.

## Authentication

Use these below to login:

- **Username**: `admin`
- **Password**: `admin`

## Build

From the repository root:

```bash
npm --prefix cf-ui run build
```

## License

This project is licensed under the Apache License, Version 2.0 - see the [LICENSE.md](../LICENSE.md) file for full details.

Copyright (c) 2024-2026 Cisco Systems, Inc. and its affiliates. All rights reserved.

Licensed under the Apache License, Version 2.0 (the "License"); you may not use this file except in compliance with the License. You may obtain a copy of the License at:

http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the specific language governing permissions and limitations under the License.

## Third-Party Notices

This project uses third-party open source components. See [THIRD-PARTY-NOTICES](../THIRD-PARTY-NOTICES) for copyright and license information.

## MAS metadata onboarding

The optional **Application ID** field is available in create/edit Form views
and as `application_id` in JSON. There are two ways to connect a MAS to its traces:

- After creating the MAS, configure tracing to use its assigned UUID as
  `application_id` and leave this field empty.
- Keep an existing tracing `application_id` and enter the same value here,
  either when creating the MAS or when editing it later.

CFN sends the configured application ID to the CE, falling back to the MAS UUID
when the field is empty. This field does not configure the tracing SDK.
Unrelated edits preserve the stored value, including JSON null/omission.
The [NOA onboarding guide](../samples/noa-trip-planner-a2a/mas/README.md#match-the-mas-to-its-telemetry)
explains its tracing ID and the separate `NOA_MAS_ID` setting.

Create and edit accept the full Management request as JSON. Form edits preserve
opaque rich metadata, omit unchanged graph/inventory fields and send explicit
clears. The Topology tab displays the stored provided graph with directed
relationships and optional Start/End markers. Agent nodes follow the fabric view:
circular nodes, a dashed outline on hover/selection, and a right-hand Inspect
panel on click. The panel shows the selected agent’s details and only its assigned
tools; nodes do not expand. Pan, zoom and fit controls use the fabric canvas
palette; a text view provides the node and relationship list. The matching
highlighted, collapsible JSON remains copyable alongside the graph.
The layout follows directed graph layers, separates return relationships and
places disconnected nodes below the connected graph without adding edges.

Provided and Observed are independent sources. An absent graph differs from an
explicitly empty graph; disabled/unavailable sources show their own status without
substituting another graph or blocking other MAS information. Observed remains
disabled until the optional source integration is connected; this UI makes no
SCOPE/CFN requests. In edit mode the graph is replaced by provided-topology JSON
using the existing Save/Cancel flow. Browsing never writes metadata or node
positions, and background refresh failures retain loaded data and unsaved edits.
See the [CFN metadata contract](../docs/discussions/0006-mas-onboarding-metadata.md)
and [NOA pasteable declaration](../samples/noa-trip-planner-a2a/mas/README.md).

Generate Management API types with `npm run generate:api`; `npm run check:api` compares without rewriting files. Both consume the committed [canonical schema](../api/mgmt/openapi/openapi.json), so no running Management service is needed. Runtime Management URLs stay as above (`CFN_UI_API_BASE_URL` for the server, `NEXT_PUBLIC_CFN_UI_API_BASE_URL` for the browser).

Generated types include the [policy configuration APIs](../api/mgmt/docs/POLICIES.md).
The workspace Policies page and MAS Policies tab use these APIs. CFN
selects REST-managed assignments and attaches policies to CE requests; the
generated types include the opt-in Management context contract.


## Policies

Complete the [source setup](#setup), with compatible Management and UI builds.
Upgrade Management before using the initial group field: older builds may ignore
unknown MAS POST fields. Management requires migration `policy_management_0012`; verify
Management `/health`, then open `http://localhost:9001/policies`.

**Policies** in the sidebar, immediately below Cognition Engines, manages the
current workspace’s policies and global defaults, using the same Default Workspace context as the other MAS screens. Create/edit the name and required **Content to detect** description; opaque
extension fields are preserved. View global seeded definitions; their edit/delete actions are unavailable. Workspace ownership and the read-only flag are independent. Policies from other workspaces are not shown or assignable. Read-only definitions can still be assigned.
Search by name, description or ID, select a row to open its `/policies/{policyId}`
details page, and use its Actions
menu to edit or delete. Descriptions are abbreviated in their own table column;
full descriptions and copyable IDs are in the details view.

Open any MAS and the **Policies** tab between Cognition Engines and Topology.
Assignments appear first, with exceptions under their roots; reusable agent groups
are in the same tab. The Policies tab badge shows the assignment total, including
exceptions, using the same nonzero-count convention as the other tabs. Select a
row to inspect it; use its Actions menu to edit,
delete or add an exception. Exception rows follow their parent assignment.
In the assignment editor, **Parent assignment (optional)** selects the existing
assignment that this assignment is an exception to. Leave it empty for an
independent assignment. Options identify the policy, source, destination, protocol
and coverage; disabled parents are marked. A parent can have several exception
assignments, while each exception selects one parent. Identical option summaries
also show their full assignment UUID to distinguish otherwise identical scopes.
Set **Decision** to **Allow** or **Deny** on each root assignment.
Exceptions display the opposite decision in the same disabled control, with
parent context; policy definitions themselves have no decision. Scope choices
are limited by the parent, including current agent/group membership. JSON accepts
omitted/null or opposite child effect; literal decisions survive mode switches.
If the parent flipped since editing began, Save rejects the stale literal and
refreshes configuration without replacing the draft. Close/reopen to load the
current decision; use the existing Retry if refresh fails. There is no silent
retry or decision rewrite. Root JSON requires an explicit allow/deny effect.

Assign a policy to one agent, a group or any registered
source, then an A2A agent/group/any or MCP server/any destination. Each assignment
selects one protocol. Named groups use an agent multi-select with search inside
the dropdown and a compact summary for multiple selections; an empty
group matches none. Changes to shared definitions/membership affect subsequent
evaluations. Referenced resources cannot be deleted until dependencies are removed.

The policy details page and assignment/group detail dialogs include a collapsible, read-only JSON
viewer of the saved resource, including IDs and metadata. Expand it and use the
copy icon to copy the displayed JSON.

Assignment and exception dialogs support **Form / JSON** for both create and
update. JSON edits one [assignment request](../api/mgmt/docs/POLICIES.md#assignments-and-exceptions)
at a time; look up/copy existing IDs in the editor. Agent selectors use
`cf_agent_id` CF UUIDs. The reference lookup identifies these as CF agent UUIDs,
shows readable names/runtime IDs and copies the UUID; group membership still uses
runtime IDs. It supplies no MAS or assignment
ID in the body. Both modes share a draft. Switching accepts incomplete fields
and preserves unsupported fields; Save validates the complete request. Malformed
JSON or field types the form cannot display stay in the JSON editor with an
error, preserving the text. PUT replaces editable state: omitted coverage/enabled use
defaults and an omitted/null parent makes a root. Edit is seeded with the saved
values. Each dialog saves through its dedicated API, independently of the MAS
metadata Save/Cancel flow; pending MAS metadata drafts are retained.

Coverage is All messages (`any`), Requests or Responses. Source/destination are
the initiating caller/callee; Responses covers the callee's reply. Missing direction
selects only All messages: narrow roots/exceptions, including denies, do not apply.
CF selects applicability; CE content decisions require an implementing CE.

MAS create **JSON** also accepts `agent_policy_groups` as shown in the
[complete onboarding example](../api/mgmt/docs/POLICIES.md#mas-configuration-and-agent-groups).
Use explicit member agent IDs declared in the same request. Form/JSON switching
preserves these groups, even though the basic create form has no group controls.
Creation is atomic; use the Policies tab/group API for subsequent group edits.
MAS edit JSON rejects this create-only field. Assignments remain separate.
