# docs/

Canonical Cognition Fabric project documentation in `cognition-fabric`. **Start with
[`architecture.md`](architecture.md)**.

Documents use these categories:

- **stable** — human-owned commitments that change deliberately
- **source** — canonical project explanation or specification
- **generated** — an index/view assembled from Beads or ADR files, not maintained by hand
- **source + generated** — a file that owns one canonical section and delegates live state to a
  generated view

## Project documents

| Document | Category | What it is |
|----------|----------|------------|
| [`roadmap.md`](roadmap.md) | generated | Epic-only roadmap snapshot. |
| [`architecture.md`](architecture.md) | source | Current Cognition Fabric implementation. |
| [`discussions/`](discussions/README.md) | generated | Open questions and discussions. |
| [`dependencies.md`](dependencies.md) | source + generated | Project-level dependency edges. |
| [`issues.md`](issues.md) | generated | Issues, risks, and disagreements. |
| [`status.md`](status.md) | generated | Current health, risks, open decisions, and ready work. |
| [`decision-log.md`](decision-log.md) | generated | Snapshot of decisions and discussions; consult ADRs for accepted CFN decisions. |

## Supporting documents

| Document | What it is |
|----------|------------|
| [`glossary.md`](glossary.md) | Source definitions, one `##` heading per term. **Start here if a term is unfamiliar.** |
| [`site/`](site/index.md) | Public documentation site source. See [preview and publication](releases.md#documentation-deployment). |
| [`target-architecture.md`](target-architecture.md) | Longer-term CF design and planned capabilities. |
| [`agent-ledger/`](agent-ledger/README.md) | Agent working guidance, separate from curated ADRs. |
| [`decisions/`](decisions/README.md) | Curated, numbered CFN architecture decision records. |
| [`specs/`](specs/README.md) | Behavioural specs and API contracts. |

## Related sources of truth

- [`../README.md`](../README.md) — concise project overview and current maturity.

## Conventions

- **Generated views are not records.** Update Beads or ADR files, then regenerate the view.
- **A settled discussion becomes an ADR.** Write `decisions/NNNN-title.md`, then close the discussion.
