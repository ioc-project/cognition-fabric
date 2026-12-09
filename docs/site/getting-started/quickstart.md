# Run Cognition Fabric and NOA

Start CF and SCOPE from published images, onboard an example multi-agent system
(MAS) called NOA A2A Trip Planner, and follow a mediated interaction in the
Management UI.

The [policy configuration APIs](../policies.md) have a separate standalone setup
and REST walkthrough. Compatible UI builds expose the top-level **Policies** menu and the MAS **Policies** tab; see the [UI guide](https://github.com/ioc-project/cognition-fabric/blob/main/cf-ui/README.md#policies). CFN attaches selected policies to CE requests,
but Template CE logs receipt only and Demo CE uses separate CE-owned rules.
Use a CE implementing the selection contract for content evaluation.

## Prerequisites

- Docker with Compose 2.24.4 or newer. The NOA sample uses the Proxy's Envoy
  runtime. The Docker kernel must support BPF and the guard initializer must
  be able to use `NET_ADMIN`.
- Git, [Go Task](https://taskfile.dev/installation/), Make, curl, uv, and an
  installed Python 3.11 or newer. The launcher uses uv to select that Python.
- An OpenAI-compatible Chat Completions endpoint and a key for a model that
  supports tool calls. Use the model name your provider expects.

The template defaults to `linux/amd64` for NOA and SCOPE workers, and
`linux/arm64` for SCOPE infrastructure and the Proxy. On an Intel or AMD
Docker host, set `SCOPE_INFRA_PLATFORM=linux/amd64` and
`ENFORCEMENT_PLATFORM=linux/amd64`. Set `NOA_A2A_PLATFORM` separately to select
the sample application's architecture. See the
[deployment platform and port settings](https://github.com/ioc-project/cognition-fabric/blob/main/deploy/README.md)
for the other selectors.

## Configure and start the platform

```sh
git clone https://github.com/ioc-project/cognition-fabric.git
cd cognition-fabric
cp .env.example .env
```

Set these values in the root `.env` file before startup.

| Setting | Value |
| --- | --- |
| `ADMIN_USER_PASSWORD` | The password Management sets when it first creates the local `admin` account. |
| `NEXTAUTH_SECRET` | A random secret. Generate one with `openssl rand -hex 32`. |
| `AI_GATEWAY_BASE_URL` | Your provider's Chat Completions API base URL. |
| `AI_GATEWAY_API_KEY` | Your provider credential. |
| `NOA_LLM_MODEL` | An explicit tool-capable model name from that provider. |

Leave `DEPLOY_CE=template` and `TEMPLATE_CE_DECISION=allow`. Keep
`DEPLOY_ENFORCEMENT` empty. NOA starts its own Proxy when you launch the sample.
Run this command from the repository root.

```sh
task deploy:up
```

The task pulls the configured images and starts the platform with the published
Python Template CE. Check Management and CFN before onboarding.

```sh
curl --fail http://localhost:9000/health
curl --fail http://localhost:9002/api/internal/diagnostics/health
```

## Onboard the NOA sample

To connect a MAS to its telemetry, either use the UUID returned by onboarding as
the tracing SDK's `application_id` and leave the optional `application_id` in
the CF MAS record unset, or keep the existing tracing ID and save it as
`application_id` on the MAS during creation or an update. NOA uses the latter
for its coordinator and agents: its declaration sets
`application_id=noa-trip-planner-mas`, while `NOA_MAS_ID` remains the CF UUID.

1. Open the Management UI at [http://localhost:9001](http://localhost:9001).
   Sign in with username `admin` and the password you set in
   `ADMIN_USER_PASSWORD` in the root `.env` file. If you are reusing an existing
   deployment, use the admin account's current password. Open
   [**Cognition Engines**](http://localhost:9001/cognitive-agents)
   in the left sidebar. Find `template-ce` and check that it shows **Enabled**
   and **Online**.
2. Open **Multi-Agentic Systems** and create a MAS. Switch to **JSON** mode and
   paste the contents of [`noa-a2a-mas.json`](https://github.com/ioc-project/cognition-fabric/blob/main/samples/noa-trip-planner-a2a/mas/noa-a2a-mas.json)
   from your checkout.
3. Save the declaration. Management associates the default `template-ce`
   automatically. If you use a CE configured for manual association, switch to
   **Form** mode before saving and choose it under **Cognition Engines**.
   Check the saved MAS's **Cognition Engines** and **Topology** tabs for the
   associated CE and the declared topology.
4. On the saved MAS page, copy the MAS ID and the ID shown on the **NOA tools**
   MCP server card into root `.env`. Use the IDs assigned by Management.

```dotenv
NOA_MAS_ID=<saved MAS ID>
NOA_MCP_SERVER_ID=<saved NOA tools MCP server ID>
```

Wait for CFN to expose the MAS before starting NOA. Substitute the ID copied
from the UI below.

```sh
curl --fail 'http://localhost:9002/api/multi-agentic-systems/<MAS_ID>'
```

## Run the trip planner

Start NOA in a foreground terminal at the repository root.

```sh
task run:full-mas
```

This builds the bundled NOA A2A app and starts its Envoy sidecar and controller
in a separate Compose project. The launcher and four Proxy images are pinned to
a tested revision and immutable multi-platform image digests in
[`dev/tools/noa_a2a.py`](https://github.com/ioc-project/cognition-fabric/blob/main/dev/tools/noa_a2a.py).
Explicit image/tag overrides opt out of those defaults. This pinning covers the
Proxy components, not all CF, SCOPE or third-party images.

Leave that terminal running. From another
terminal, check that NOA is ready.

```sh
curl --fail --write-out '\n' http://127.0.0.1:8125/ready
```

Once the response is `{"status":"ready"}`, ask the sample about a schedule.
This request makes several model and tool calls and can take a minute or more.
The endpoint sends its JSON response after the trip planner finishes.

```sh
curl --fail --write-out '\nHTTP %{http_code} in %{time_total}s\n' \
  http://127.0.0.1:8125/ask \
  -H 'Content-Type: application/json' \
  -d '{"question":"Use the schedule documents to show me train schedules from Luminos to Celestia."}'
```

The last line shows the HTTP status and elapsed time. Look for `HTTP 200`
and a usable answer in `final_answer`. Tool choices and answer wording can
vary by model.

If the Proxy blocks a model call and its error reaches `/ask`, NOA returns HTTP
403 with `detail.code: enforcement_denied`. A recognized enforcement outage
returns HTTP 503 with `detail.code: enforcement_unavailable`; it is not a policy
denial. These messages identify the pinned Proxy's local HTTP replies, not every
provider 403 or tool failure. They do not change the policy or retry the blocked
call. Consult the audit trail for the authoritative decision and upstream state.

## Read the audit trail

Open the saved MAS in Management and select **Audit** to open **Audit Trail**.
Use **Group by Trace ID** to find the newest trace from your request. Expand
the group and inspect one mediated call.

- **CE Invoked** shows the selected CE and the decision CFN returned.
- **Proxy Mediated** shows what the Proxy applied. Choose **Show audit JSON**
  for an allowed call that finished upstream and check `audit_information` for
  `applied_outcome: APPLIED_OUTCOME_ALLOWED` and
  `upstream_invocation: UPSTREAM_INVOCATION_STATE_COMPLETED`.

Use the trace and span fields to correlate the decision with its mediated call.
An MCP request in the trace shows that the sample delegated work and exercised
a tool. See [Enforcement](../enforcement.md#record-the-result) for the two RPCs
that produce this evidence.

## Inspect and stop

```sh
task noa:status
task proxy:logs
```

Press Ctrl+C in the NOA terminal or run `task noa:down` to retire the MAS
runtime and its Proxy. Then stop the platform. These commands preserve volumes.

```sh
task deploy:down
```

See the [deployment guide](https://github.com/ioc-project/cognition-fabric/blob/main/deploy/README.md)
for image selection and deployment troubleshooting.

## Troubleshoot Proxy startup

`native controller did not qualify the desired enrollment before timeout` means
the Proxy did not finish preparing the runtime. It is not a CF policy denial.
Inspect the retained enrollment and controller logs before retrying:

```sh
task noa:status
task proxy:logs
```

The pinned Proxy can hide the underlying Docker error behind
`Docker prepare scoped infrastructure dependency failed`. One possible cause is
exhaustion of Docker's default address pools, especially after running several
isolated demos. Docker then reports `all predefined address pools have been fully
subnetted`. Increasing the enrollment timeout does not resolve that condition.

To check whether Docker can allocate another default subnet, create and remove
one temporary internal network. No application is attached to it:

```sh
network="cf-network-check-$(date +%s)-$$"
if docker network create --internal "$network"; then
  docker network rm "$network"
fi
```

A successful check proves only that one subnet is available, not that the full
runtime has enough capacity. If allocation fails, inspect existing networks:

```sh
docker network ls
docker network inspect <network-name>
```

Retire unused demos through their own teardown commands. Remove a remaining
network only after confirming its owner and that it is no longer needed; a stopped
demo may still depend on it. Do not use blanket network/system pruning or delete
database volumes as a startup fix. If all networks are needed, configure suitable,
non-overlapping [Docker default address pools](https://docs.docker.com/engine/network/#automatic-subnet-allocation).
Changing daemon address pools requires a Docker restart, which can interrupt other
workloads.

After addressing the failure, press Ctrl+C to stop following logs, then retire
the incomplete NOA enrollment and retry. These commands preserve application volumes:

```sh
task noa:down
task run:full-mas
```
