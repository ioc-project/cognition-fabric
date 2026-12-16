# CF agent ledger

This is shared working memory for agents planning, implementing, and reviewing changes
within Cognition Fabric. It records settled, non-obvious guidance that would prevent
a repeated mistake or a review concern that has already been considered and rejected.
It is not an architecture decision record or a substitute for a current contract.

Read the [CF architecture](../architecture.md) and [local workflow](../../dev/README.md), then
consult this index and only notes relevant to the task. Use TOME and the local
agent notes for project-level architecture context. The curated
[ADRs](../decisions) record architecture decisions separately from these notes.
If a note conflicts with current architecture, an applicable ADR,
or observed code, surface the conflict instead of silently following the note.

## Active guidance

- [Source and Pages checks](source-and-pages-checks.md) — tracked source coverage,
  Pages path normalization and current/historical repository references.
- [CI image build boundaries](ci-image-builds.md) — component-specific emulation,
  typed image-job opt-out and manual publishing of images for both architectures.
- [Helm chart packaging](helm-charts.md) — parent chart at `deploy/helm/cognition-fabric/`
  with unpacked subcharts (`cf-mgmt`, `cfn`, `cf-ui`) and the `ioc-scale-db`
  chart (`deploy/helm/ioc-scale-db/`) as a registry dependency, standalone
  `deploy/helm/template-ce/`, per-chart `helm/<chart>/vX.Y.Z` release tags,
  `task helm:up` as one release, per-component `task helm:*:up` for hybrid
  installs, and Secret vs ConfigMap.
- [CE evaluation response](ce-evaluation-response.md) — legacy binary compatibility,
  independent fixtures and bounded CE-specific audit JSON.
- [CFN disposition audit semantics](disposition-audit.md) — producer identity,
  resource associations, event types and processing success for issue #34.
- [Shared Proxy audit contract](proxy-audit.md) — minimal schema, contract ownership,
  canonical outcome filtering and the Proxy delivery boundary for issue #41.
- [CE endpoint ownership](ce-endpoint-ownership.md) — registration and reconnect ownership,
  unchanged HTTP health contract, and protection against stale probe results.
- [Local NOA A2A enforcement](local-noa-enforcement.md) — source/proxy setup,
  configuration ownership, and the boundary between routing and content evidence.
- [MAS onboarding validation](mas-onboarding-validation.md) — backend enforcement
  of semantic constraints, snapshot retention, transaction lock order, and CE
  metadata retrieval compatibility.
- [CFN process-level integration tests](cfn-process-integration-tests.md) —
  Taskfile/CI Postgres split, `go run` SUT, and network-edge mocks.
- [UTC timestamp ownership](utc-timestamps.md) — UTC storage/output, opaque CE
  evidence and config timestamp comparisons.
- [CE MAS association sync](ce-mas-association-sync.md) — discovery pull vs
  GET-by-id 404, no notification replay, image health 8081 vs local stack 8082.

## Maintaining the ledger

- Add or update a note only when the point is settled, supported by evidence, and
  likely to matter again. Do not add every task outcome, open question, or proposed
  architecture here.
- Give each note a narrow scope, the guidance, why it applies, links to the
  supporting discussion, PR, specification, ADR, or code, and a trigger for
  reconsidering it. Distinguish an agreed choice from an observation of current code.
- Index only guidance that still applies. Revise or remove stale guidance from the
  active index when the system changes; Git history retains earlier versions.
  Review ledger changes in the normal PR for the work that motivated them.
- Curated architecture decisions use the ADR process under `docs/decisions/`.
  An agent-ledger note neither creates nor supersedes an ADR.

A focused note can use this shape:

```markdown
# Short title

**Scope:** Component, release, or workflow where this applies.
**Guidance:** What an agent should do or avoid raising again.
**Why:** What was established, including any rejected alternative.
**Evidence:** Links to the source and its status.
**Revisit when:** The change that would make this guidance stale.
```
