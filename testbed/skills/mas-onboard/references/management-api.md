<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# Management API and application identity

Use the supplied Management origin. Its `/api/openapi.json` and `/api/docs`
describe the deployed request/response contract; discover changes there rather
than importing CF source or assuming the host checkout's version. Onboarding
stores declarations; provisioning remains the MAS runner's responsibility.

## Requests

| Request | Purpose and expected shape |
| --- | --- |
| `GET /api/workspaces` | Resolve workspace UUIDs; response has `workspaces` and `total`. |
| `GET /api/workspaces/{workspace_id}/multi-agentic-systems` | Inspect existing declarations; response has `systems`. Read every page if the deployed API paginates. |
| `POST /api/workspaces/{workspace_id}/multi-agentic-systems` | Create from `onboarding.json`; current success is 201 with `id` and `name`. |
| `GET /api/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}` | Read saved description, agents, MCP servers, metadata and CE associations. |
| `GET {cfn_url}/api/multi-agentic-systems/{mas_id}?metadata=true` | Verify CFN can read the saved identities; default local CFN origin is `http://127.0.0.1:9002`. |

Resolve the workspace's actual CFN and URLs from user input or documented API
responses, not its name or a guessed port. If enumeration fails, stop creation;
failure to list is not an empty inventory. Do not use the agent identity query
as a repository-source lookup: it serves a different identity contract.

Use a bounded HTTP client, for example 10-second connection/read limits and a
2 MB JSON response bound. Handle larger documented/paginated inventories
deliberately rather than silently truncating them. Validate status, JSON type
and expected fields before use. URL-encode path segments and use a JSON serializer
for requests; do not concatenate user text into shell commands or JSON strings.
Send `Content-Type: application/json` for POST. Keep response bodies private
until a safe summary is selected; they can contain app metadata/configuration.

Use the endpoint's documented authentication and user-supplied token/credential
file when required. Never invent authentication, collect credentials for an
unrelated endpoint, disable TLS verification or forward Authorization on a
redirect. Do not follow Management redirects automatically; resolve the correct
origin first. The standard local testbed uses a trusted loopback deployment;
remote deployments require their documented access and TLS configuration.

## Source marker and matching

Append this bounded, parseable block to the human description, preserving its
existing prose when adapting a supplied declaration. Omit unknown lines.

```text
[ioc-testbed-source-v1]
repository: https://github.com/example/support-assistant
subdirectory: examples/assistant
image_repository: ghcr.io/example/support-assistant
revision: v1.4.0
image: ghcr.io/example/support-assistant:1.4.0
[/ioc-testbed-source-v1]
```

Accept only one well-formed marker block. Reject embedded newline/control
characters in marker values; never place credentials, URL userinfo, signed URL
parameters or local filesystem paths in a description. A local source directory
can be associated with its verified remote repository. If local source has no
durable identifier, or documentation-only/pasted input supplies neither a
repository nor an image, ask for that source information or the user's explicit
acknowledgement that reliable cross-session source matching is unavailable.
Record that limitation in the private README, omit an empty/misleading marker,
and perform the unmarked plausible-match checks below before creation. Do not
fabricate a public URL or treat the acknowledgement as permission to ignore an
actual match.

For GitHub, normalize repository variants such as HTTPS URLs, SSH clone URLs,
optional `.git` and trailing slash to `https://github.com/owner/repository`;
owner/repository casing is not an application distinction there. Do not lowercase
paths on other Git hosts without evidence they are case-insensitive. Normalize
the application subdirectory as a repository-relative path; repository root is
`.`. Separate branch/commit and application subdirectory from browser URLs using
source evidence; ask when that split is ambiguous. Never interpret two different
apps in a monorepo as identical merely because the repository matches.

Use `(repository, subdirectory)` as the primary source identity. For image-only
input, use the image repository, stripping tag/digest but retaining a registry
port and normalizing familiar Docker Hub shorthand. Pin the exact image version
separately. If both sides have repository identities, compare those first;
otherwise compare known image repositories as a possible match. An image/tag
upgrade, changed display name or changed documentation URL does not establish a
new application. Conflicting or malformed markers are ambiguous, not no match.

Check the target workspace. Also warn about matches in other workspaces that
were inspected or explicitly requested; state the searched scope. On older
registrations without a marker, inspect descriptions/documentation URLs,
application IDs, names and available agent/MCP inventory for a plausible match.
`application_id` and MAS names are hints, not global unique source keys. Any
plausible match pauses creation for the user's decision. Do not claim global
duplicate prevention: CF enforces MAS name uniqueness per workspace, not source
uniqueness. Concurrent source-based creates and legacy unmarked records remain
limitations; recheck immediately before the POST.

## Create, readback and recovery

The current create schema requires only `name`; include supported optional
`description`, `application_id`, `agents`, `mcp_servers`, `tools`, `topologies`,
`documentation` and related metadata when there is evidence for them. Do not put
LLM keys or other runtime secrets into `config` or metadata. Agent IDs and native
tool definitions must describe the real application. A partial graph uses
`source: provided`, `completeness: partial`, valid `nodes` and `edges`; inference
and evidence provenance belong in available metadata/documentation and the
private README, not an unsupported `source: inferred` enum.

Before POST, retain the exact nonsecret request, target workspace/origin and
chosen name in the private bundle. On success save `receipt.json` immediately,
including the returned MAS UUID and target. A readback is still required: the
create response does not return MCP IDs. Resolve each `mcp_servers[].id` by its
exact server name, and verify `agents[].agent_id` against runtime identities.
Do not use the first MCP entry by position or `cf_agent_id` as an agent runtime ID.

Treat a timeout, lost response or server error as potentially committed. Before
any retry, list/read the intended name and source and compare to the saved request.
A 409 also requires readback and duplicate resolution. If the result cannot be
identified unambiguously, stop and report the uncertain outcome; do not repeat
POST or update an existing object automatically. A later mapping, validation or
startup failure does not authorize deletion of the created MAS.

After creation, verify CE associations through the saved declaration. Default
auto-associations can attach enabled CEs; explicit association changes require
the user's requested CE selection. For enforcement the MAS needs an eligible,
enabled, online CASA CE on its workspace's CFN. A DETECTIVE registration such as
RADAR does not by itself satisfy CASA enforcement eligibility. Do not change CE
enabled state or policy as part of onboarding. CFN synchronization is asynchronous:
retry its public MAS GET with bounded waits (up to 60 seconds), reporting failure
without another create when identities remain unavailable.
