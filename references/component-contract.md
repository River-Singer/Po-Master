# Component contract

PoMaster stable component IDs are partitioned into two classes.

**Core component IDs** carry authoritative BP/frontend/backend delivery ownership and hold `outputs/**` write authority. There are exactly five core IDs and they must never be reused for another domain:

- `frontend-hard-spec`
- `backend-hard-spec`
- `what-bp-should-do`
- `what-frontend-coding-should-do`
- `what-backend-coding-should-do`

**Role component IDs** (introduced in `structure_version: 5`) hold SOP-node-scoped sub-skill catalogs. They are `active` status with `sync_policy: authoritative-package-source`, but their `output_ownership.active_roots` is empty — they own **no `outputs/**` write authority**. Current role IDs (four):

- `what-architect-should-do` (SOP nodes N0, N3)
- `what-tester-should-do` (SOP nodes N5, cross-cutting X-DBG)
- `what-designer-should-do` (SOP node N2)
- `what-documenter-should-do` (SOP node N7)

Adding a role component ID (or a new class) is a controlled structure migration governed by `.trellis/spec/pomaster/structure-migration-policy.md`. Once introduced, a component ID is fixed and must never be reused for another domain.

A run records every ID with one load state:

- `loaded`: the component entry was loaded and may return `changed`, `already_current`, `no_relevant_impact`, or `blocked`.
- `not_applicable`: task/diff routing proved the domain unrelated; `decision` is null.
- `unavailable`: the intended active component is not installed or not yet published; `decision` is null.
- `placeholder`: historical compatibility for an intentionally reserved slot;
  no structure-v7 core component currently uses it.

For vendored components, verify byte integrity, read the complete original `SKILL.md`, and only then apply the adapter. An adapter may narrow output ownership and integrate receipts, but it cannot replace or edit the original workflow. Load only task-relevant references after the original entry selects them.

`what-bp-should-do/original/**` is not vendored external content: its manifest lock declares `package://components/what-bp-should-do/original` with `package-internal-fork` authority and `authoritative-package-source` synchronization. The immutable `external/**` snapshot is historical provenance only. This migration makes the internal compiler the sole runtime producer of `.trellis/spec/guides/product/BP-BLUEPRINT.md`; the legacy `outputs/bp/BP-BLUEPRINT.md` path is compatibility-only and is never dual-written.

Structure v7 activates both backend core slots without changing their IDs or
order:

- `backend-hard-spec` is a `vendored` 71-file provider. It owns only the
  provider-managed universal baseline under `.trellis/spec/backend/**`; its
  source provenance is an executable include allowlist, not a lock over the
  authoring repository.
- `what-backend-coding-should-do` remains `active` and now supports backend
  prepare/maintain/closeout plus its preserved receiver-only mode. Lifecycle
  initialization never writes receiver artifacts, and receiver review never
  initializes lifecycle outputs.

The backend authority classes are fixed: BP facts → managed backend code
baseline → outputs/handoffs evidence → guides/lifecycle manuals.
`.trellis/spec/guides/**` is a shared project knowledge surface: exact
component-owned living manual files are declared in the manifest, while
top-level thinking guides and PoMaster guide contracts remain native Trellis
owned.

For role components, main-agent behaviour is: read the role's `SKILL.md` for role positioning and sub-skill index, then open the specific sub-skill's canonical Chinese `SKILL.md`. Parallel `SKILL.zh.md` shadow files are not part of the current model. Sub-skill scripts (e.g. `quality-architecture-gate` Node scripts) may only execute after main-agent + user explicit confirmation; the adapter never invokes them autonomously (`execution_hint: manual_invoke_only` in every router recommendation).
