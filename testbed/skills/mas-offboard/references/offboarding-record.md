<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# Offboarding record and fresh onboarding

All paths here resolve from the testbed root. This is the common contract for
`mas-offboard` and `mas-onboard`; it is local progress/evidence, not a replacement
for current Management state or an authorization source.

## Private record

Write `offboarding.json` beside the selected bundle's original `receipt.json`.
For metadata-only targets without a bundle, create a unique record directory
under `private/mas/` and mark it as a record rather than a launchable bundle.
If several bundles share the exact MAS UUID/target, keep one canonical operation
record and list the others; do not create conflicting independent operations.
Find matching records in `private/mas/*/offboarding.json` by exact normalized
Management origin, workspace UUID and MAS UUID, not just a source/name.

Before writing, confirm Git ignores the destination; in a copied standalone
testbed verify the included `private/` ignore rule and private permissions.
Use contained, atomic writes, directories 0700 and secret/private records 0600.
Reject symlinks escaping the testbed or aliasing another instance. Keep the
original bundle and creation receipt in place until verified offboarding;
retain saved `.local/mas/` and Proxy inputs afterward as well.
Never store credentials, complete environments or raw app/log bodies here.

Example structure (replace placeholders with verified values):

```json
{
  "version": 1,
  "kind": "bundle",
  "status": "in_progress",
  "management_url": "http://127.0.0.1:9000",
  "workspace_id": "<workspace-uuid>",
  "mas_id": "<mas-uuid>",
  "name": "Support assistant",
  "source": {"repository": "https://github.com/example/support-assistant", "subdirectory": "."},
  "baseline": {"observed_at": "<UTC-instant>", "updated_at": null, "creation_receipt": null, "cognition_engine_ids": ["<ce-uuid>"], "mcp_servers": [{"id": "<mcp-uuid>", "name": "Support tools"}]},
  "related_bundles": [],
  "instances": [
    {"instance": "support-one", "project": "ioc-testbed-mas-support-one", "bundle_directory": "private/mas/support-one", "retirement": "pending"}
  ],
  "registration": {"request": null, "delete_attempted_at": null, "delete_http_status": null, "absence_verified_at": null},
  "cfn": {"id": "<cfn-uuid>", "origin": "http://127.0.0.1:9002", "verification": "pending", "observed_config_version": null, "discovery_observations": []},
  "cleanup": {"status": "pending", "directories": [], "completed_at": null},
  "started_at": "<UTC-instant>",
  "completed_at": null,
  "notes": []
}
```

`kind` is `bundle` while the app bundle exists or `record` for a metadata-only
directory or one reduced to its receipt and optional `.env` after cleanup.
`related_bundles` lists other bundle paths sharing this exact
target/operation, or is empty; their instances remain listed in `instances`.
`status` is `in_progress`, `incomplete` or `offboarded`. Instance `retirement`
is `pending`, `retired`, `not_launched` or `unresolved`; only `retired` and
`not_launched` permit registration deletion.
An empty instance list requires verified metadata-only/no-runtime evidence in
`notes`. CFN verification is `pending`, `removed`, `not_applicable` or `unverified`.
Record explicit UTC instants and concise evidence/observations for completed
stages. Keep a CFN ID when assigned; use null with evidence when never assigned.
`source` is verified nonsecret source identity, omitting unknown fields.
Before deletion, retain a `baseline` from successful public API reads: observation
time, exposed update instant (null if unavailable), original creation receipt
path when one exists, and the complete `cognition_engine_ids` list from the MAS
read (empty if no CEs are associated). Also save the assigned `cfn.id` and resolved
public `cfn.origin` before DELETE; both are null with evidence if never assigned.
The UUID comes from the selected Management workspace's `cfn_id`. The origin
comes from the matching bundle's `mas.json` `cfn_url` (runner default
`http://127.0.0.1:9002` when omitted for the standard local deployment) or the user;
for an assigned CFN, ask the user only if neither source resolves its address.
Management's CFN record, MAS detail and creation receipt do not supply a CFN URL.
Node-reported `ip_address`/`port` do not establish host reachability and must not
be combined into a URL.
Record the address source in `notes` and reconcile conflicting targets before
DELETE; a UUID alone does not establish an address.
Save all targets before DELETE so discovery can resume after the MAS detail and
its CE association list disappear.
The top-level target/name/source and scoped CFN/instance
evidence complete this nonsecret identity summary. For registrations created
outside the runner, `creation_receipt` can be null; the retained API baseline is
required instead. Never fabricate a receipt or save raw configuration/secrets.
`baseline.mcp_servers` retains canonical MCP UUIDs and names when known, resolved
from the pre-deletion MAS read or verified identity inputs. Use an empty list
only for a verified MAS with no MCP servers; do not invent IDs or names. Fill
this before removing original receipts or identity files. Keep the MAS UUID in
`mas_id`.
After completed cleanup, an original receipt path is historical and need not
exist. Keep its nonsecret identity/source evidence in `offboarding.json` before
removing it; later validation must not require deleted app files.

For applicable CFN verification, use the saved origin and only saved pre-deletion
CE IDs on resume. Keep one latest `discovery_observations` item per queried CE:
`ce_id`, `http_status`, `mas_present` (boolean only for HTTP 200 with a valid
`mas_ids` UUID array, otherwise null) and `observed_at`. The
[public CFN CE contract](https://github.com/ioc-project/cognition-fabric/blob/main/api/ce/openapi/cfn-ce.yaml)
defines that response field. The selected MAS UUID absent from a valid `mas_ids`
supplies scoped snapshot evidence; an empty array is valid. Missing, null or
malformed `mas_ids` is inconclusive, not absence. The contract is published in
the repository; CFN need not host a documentation route. Retain incomplete status
while an observed discovery still contains the MAS. A discovery 404, CFN MAS GET
404 or Management desired version alone cannot establish applied removal.
Preserve unverified status when no suitable
public snapshot evidence is available, including CE-less assigned registrations.
Documented alternative applied-snapshot evidence belongs in `notes`; do not invent
an applied-version endpoint or treat a desired version as an applied version.

Before DELETE, populate `registration.request` with the method, exact API path
and query object `{"_purge": false}`, plus the attempt time. The origin/workspace/
MAS fields must agree with that request; do not save authentication headers.
If transport/result is uncertain, set incomplete and retain that attempt; inspect
current API state before any resume action. A resume of successful absence must
not send another DELETE. Do not reset progress or mint a new operation to hide
an uncertain attempt. `completed_at` is set only when `status` becomes offboarded.
An offboarded record requires all authorized runtimes retired/not launched,
Management absence and applicable CFN removal verified; preserve all evidence
and record unobserved best-effort CE notifications separately.

## Completed-folder cleanup

Only a currently verified `offboarded` target permits cleanup. Preserve all app
files for an incomplete or uncertain offboarding. `cleanup.status` is `pending`,
`incomplete` or `complete`, independent of registration/runtime completion.
Missing cleanup data does not establish completed cleanup.

Before deleting files, populate `cleanup.directories` with one entry per exact
owned private folder, including related folders. Each entry has:

- `path`: verified testbed-relative directory.
- `planned_removals`: exact relative entry names to remove, captured before deletion.
- `env_present`: whether that folder's top-level `.env` existed before cleanup.
- `retained_files`: null until verified, then that folder's actual survivor names.
- `status`: `pending`, `incomplete` or `complete`.

Keep the canonical `offboarding.json` and each folder's existing top-level
`.env` only. Do not create
a missing `.env`, change its contents or permissions, or keep backup copies of
the discarded files. Preserve the receipt's full nonsecret baseline, IDs, address
and verification evidence, including useful identity fields from files about to
be removed. No original creation receipt is needed after that consolidation.

Do not delete through symlinks, clean the shared parent, or remove a folder used
by another registration/runtime. Keep any serialization lock outside the app
folder. Persist partial cleanup and errors in the retained receipt; resume only
cleanup after rechecking ownership/state. Never repeat DELETE or clear the
offboarding evidence to retry file removal. Verify each folder's actual survivors
against its own expected receipt/`.env` presence and confirm `.env` unchanged
before marking that entry complete. Never prefill survivor lists from the plan.
Set `cleanup.status: complete`, `cleanup.completed_at` and `kind: record` only
after every recorded directory is complete; an empty/unverified directory list
does not establish completed cleanup.
Retain `.local/mas/` and Proxy-owned resources; the reduced app folder is history,
not a runnable bundle or a prerequisite for validating the offboarding receipt.

## How onboarding uses it

1. Enumerate the target workspace through successful complete authorized API
   reads. A current active exact/plausible source match still triggers the usual
   duplicate decision. A local `offboarded` label never hides an active API row.
2. For a known historical match, validate the record version, status,
   exact target IDs, source, retained pre-deletion API baseline, any original
   creation receipt when still available and completed stages. A verified API
   baseline remains sufficient when completed cleanup removed the original
   receipt, or the registration was created externally. Verify current Management
   absence with a successful active inventory
   plus detail 404, or
   another explicit deleted-state representation documented by the target API.
   A lone 404 or inaccessible/missing inventory is insufficient. A malformed or
   inconsistent record is not deletion evidence; resolve ambiguous target/source
   or unavailable active state before proceeding.
3. Only an `offboarded` record meeting this record contract establishes completed
   offboarding. If an identity-consistent nonterminal record has current verified
   Management absence, report its open stages and recovery action (resume
   `mas-offboard`); it does not block an isolated fresh onboarding with new IDs.
   Keep its status incomplete and do not claim retirement/CFN synchronization or
   retry its DELETE as an onboarding side effect. In both cases the old name,
   IDs, instance and paths remain historical/occupied, never reusable inputs.
   Keep duplicate checks for other active registrations of the same app.
4. Allocate an unused runner instance and `private/mas/<instance>/` directory;
   also require `.local/mas/<instance>/` and the canonical Compose project to be
   unused. Retained retired names/state are occupied, not disposable. Select new
   free app ports/networks where needed. Never overwrite, move or copy old Proxy
   state, installation inputs or canonical IDs into the new installation.
5. Choose a fresh available CF display name when the user has not required an
   exact name, for example an app name qualified by the new instance. Recheck
   active names immediately before POST. The API's soft-delete schema does not
   establish whether old names remain reserved. If the requested name is known
   historical, prefer a fresh qualified name unless exact reuse was requested.
   Do not silently substitute an explicitly requested name. A server name
   conflict requires readback/reconciliation or the user's name choice; never
   purge, rename, resurrect or hard-delete the old record to resolve it.
6. POST a fresh declaration through Management, retain its new create receipt,
   resolve newly returned MAS/MCP IDs by exact names and verify them through CFN.
   Do not carry retired UUIDs forward. Standard create-outcome recovery rules
   still apply; a failed/uncertain POST is not permission to create duplicates.

The fresh bundle has its own native configuration. A cleaned historical folder
containing only its receipt and `.env` remains occupied; never relaunch it or
require its removed Compose/declaration files. Historical receipts are not
permission to copy provider credentials; the user can explicitly select reuse
of particular settings. No full purge is required for this workflow. Stable
application telemetry IDs can still group multiple deployments if the image
cannot vary them; report that app limitation separately from CF identity reuse.
