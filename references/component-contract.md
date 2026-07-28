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
- `placeholder`: the slot is intentionally reserved; `decision` is null.

For vendored components, verify byte integrity, read the complete original `SKILL.md`, and only then apply the adapter. An adapter may narrow output ownership and integrate receipts, but it cannot replace or edit the original workflow. Load only task-relevant references after the original entry selects them.

For role components, main-agent behaviour is: read the role's `SKILL.md` for role positioning and sub-skill index, then open a specific sub-skill's `SKILL.md` (upstream) or `SKILL.zh.md` (Chinese shadow). Sub-skill scripts (e.g. `frontend-quality-architecture-gate` Node scripts) may only execute after main-agent + user explicit confirmation; the adapter never invokes them autonomously (`execution_hint: manual_invoke_only` in every router recommendation).
