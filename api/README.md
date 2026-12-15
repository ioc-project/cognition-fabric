# Cognition Fabric API contracts

Every interface crossing the CF boundary lives here, grouped by audience.
The api/ Go module is versioned independently with api/vX.Y.Z tags; its current
version metadata is 1.0.0. The Go module path is
`github.com/ioc-project/cognition-fabric/api`. Existing protobuf packages and
field numbers are preserved. Local CFN and Demo CE builds use the API module in
this checkout. See [component releases](../docs/releases.md) for version metadata
and tagging.

Enforcement `GetDispositionPayload.direction` is optional (field 8). CFN always
assigns the existing CE `EvaluateRequest.direction` field 6, using UNSPECIFIED for
omitted or unknown values. Optional Proxy `AuditRecord.direction` (field 30) is
retained as producer evidence. See [direction semantics and compatibility](enforcement/docs/proxy-audit-ingestion.md#direction).

| Contract | Implementer | Caller | Stability and audience |
| --- | --- | --- | --- |
| [CE registration and discovery REST](ce/openapi/cfn-ce.yaml) | CFN | CEs | External existing CE contract |
| [CE Evaluate/GetInfo gRPC](ce/proto/ce/v1/ce.proto) | CE | CFN | External v1 wire contract |
| [CE health callback](ce/openapi/ce-callbacks.yaml) | CE | CFN | External existing health contract |
| [Optional MAS lifecycle notification callback](ce/openapi/ce-callbacks.yaml) | CE | CFN | External existing notification contract |
| [GetDisposition/AppendAuditRecord gRPC](enforcement/proto/enforcement/v1/enforcement.proto) | CFN | Enforcement Proxy; direct-enforcement MAS runtimes | External v1 wire contract |
| [Management REST](mgmt/openapi/openapi.json) | cf-mgmt | cf-ui, CFN, CI and local tooling | Internal for now; onboarding/management may become external later |
| [MAS onboarding declaration](mgmt/docs/MAS_METADATA.md) | cf-mgmt | cf-ui, CI and local tooling | Internal for now |
| [Policy configuration REST](mgmt/docs/POLICIES.md) | cf-mgmt | Management clients | Workspace policies, global defaults, MAS scopes and opt-in enforcement context |

Management endpoints `/api/cognition-fabric-nodes/register`,
`/api/cognition-fabric-nodes/{id}`, `/api/cognition-fabric-nodes/{id}/heartbeat`, and
`/api/cognition-engines[/{ce_id}]` are internal CFN-to-Management interfaces,
called by CFN and partly cf-ui. They remain in the Management REST specification;
they are not third-party CE or Proxy contracts.
CFN `/api/internal/*` endpoints remain documented under [cfn/](../cfn/docs/api/)
only. The shared audit tables are internal. SCOPE interfaces are owned by SCOPE.

## Generated bindings and verification

CE Go bindings are in `ce/v1`, Enforcement bindings in `enforcement/v1`.
CFN and Go Demo CE use local module replacements, with the root `go.work` for
local development. Python Template CE bindings are generated directly
from the canonical protos here; there are no active sample proto copies.

Install the [pinned protobuf tools](#install-the-protobuf-tools) before generating
or checking bindings. Run `task api:proto` from the repository root to regenerate Go and Python
bindings. `task api:proto:check` generates temporary output and compares it to
the current working tree. The protobuf compiler is protoc 35.1 with protoc-gen-go
v1.36.12 and protoc-gen-go-grpc 1.6.2. `PROTOC` can select the pinned compiler;
plugins must be on PATH. Template CE uses its locked grpcio-tools environment.
Run `task api:test` and `task api:lint` for module checks; no root `.env` is
required. CFN tests also check the CE REST and callback specifications against
existing handlers.
Run `task api:openapi:check` for structural validation of both public CE
OpenAPI documents with the pinned isolated validator.

The historical CE descriptors and binaries under `ce/v1/testdata/legacy/`,
Template CE `tests/fixtures/legacy-ce.protoset`, and Demo CE
`internal/engine/testdata/legacy-ce.protoset` are frozen compatibility evidence.
Never regenerate or modify them when refreshing current bindings. Their old
source paths and module options are intentional provenance.

CE `EvaluateRequest.policy_selection` (field 22) carries authoritative selected
assignments, complete REST policy objects and matched exceptions. Each
PolicyApplication carries effect (allow/deny, field 5); policy definitions have
no effect, and exception applications carry the parent decision's opposite. It is always
present from upgraded CFN, including empty selections. See the
[policy selection contract](ce/docs/policy-selection.md) for filtering, bounds,
audit, legacy absence and the Management-before-CFN upgrade order.

The shared [policy context fixture](mgmt/testdata/policy-context-v1.json) locks the
Management REST producer to the CFN consumer. Management's
`tests/test_policy_context_contract.py` verifies actual API output, normalizing
generated UUIDs and UTC timestamps. CFN's policy tests decode the same fixture
and check A2A/MCP selection, groups, direction, exceptions and complete policy
delivery. The process integration suite also sends this context through a CFN
process to a mock CE. Run the normal Management and CFN test suites and
`task test:integration` when changing this contract; see the
[development guide](../dev/README.md) for setup.

Root `task proto` and `task proto:check` are aliases for the shared generators.
Tool overrides such as `GO=/path/to/go task api:test` or
`task api:proto PYTHON=/path/to/python` are supported. `PROTOC` selects the pinned
compiler through the environment. Exported shell settings override root dotenv.

## Install the protobuf tools

The generated bindings are committed. These tools are needed for generation,
drift checks and the aggregate `task check`; running the published CF stack does
not require them.
Use Go 1.25.9+ and install Task, Python 3.11+ and uv as described in the
[development prerequisites](../dev/README.md#layout-and-prerequisites) before
running the Task generation commands.

| Tool | Required version |
| --- | --- |
| `protoc` | `35.1` |
| `protoc-gen-go` | `v1.36.12` |
| `protoc-gen-go-grpc` | `1.6.2` |

Install the versioned compiler from the public
[Protocol Buffers release](https://github.com/protocolbuffers/protobuf/releases/tag/v35.1).
Select the archive for your machine:

| Platform | Archive |
| --- | --- |
| macOS, Apple Silicon | `protoc-35.1-osx-aarch_64.zip` |
| macOS, Intel | `protoc-35.1-osx-x86_64.zip` |
| Linux, x86-64 | `protoc-35.1-linux-x86_64.zip` |
| Linux, ARM64 | `protoc-35.1-linux-aarch_64.zip` |

Run the following in a terminal with Go, curl and unzip installed. Set the first
line to the archive from the table. Windows developers using WSL follow the
Linux instructions; native Windows installations can use the release's `win64`
archive and the [upstream installation guide](https://protobuf.dev/installation/).

```bash
# Example: macOS on Apple Silicon. Choose your platform's archive above.
cf_protoc_archive=protoc-35.1-osx-aarch_64.zip
cf_protoc_tmp="$(mktemp -d)"
curl --fail --location --retry 3 \
  "https://github.com/protocolbuffers/protobuf/releases/download/v35.1/$cf_protoc_archive" \
  -o "$cf_protoc_tmp/protoc.zip"
unzip -o "$cf_protoc_tmp/protoc.zip" 'bin/*' 'include/*' -d "$HOME/.local"
rm "$cf_protoc_tmp/protoc.zip"
rmdir "$cf_protoc_tmp"

GOBIN="$HOME/.local/bin" go install google.golang.org/protobuf/cmd/protoc-gen-go@v1.36.12
GOBIN="$HOME/.local/bin" go install google.golang.org/grpc/cmd/protoc-gen-go-grpc@v1.6.2
export PATH="$HOME/.local/bin:$PATH"
```

This is a user-level tool installation outside the checkout. Put the PATH line
in your shell startup file (`~/.zshrc` or `~/.bashrc`) if that directory is not
already on PATH. Package-manager defaults may select a different compiler
version; the generator requires the exact versions above for reproducible output.

Verify tool selection, then check the bindings from the repository root:

```bash
command -v protoc protoc-gen-go protoc-gen-go-grpc
protoc --version             # libprotoc 35.1
protoc-gen-go --version      # protoc-gen-go v1.36.12
protoc-gen-go-grpc --version # protoc-gen-go-grpc 1.6.2
task api:proto:check
```

Use `task api:proto` when intentionally regenerating the bindings. Template CE's
Python generator continues to use its locked uv environment.
