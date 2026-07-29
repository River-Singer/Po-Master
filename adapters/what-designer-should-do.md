# what-designer-should-do adapter

Use for pre-development visual design and design handoff work: prototype-to-tokens extraction, brand/visual guidelines, design system tokens, theme factories, and canvas-based static design assets.

1. Read the complete `components/what-designer-should-do/SKILL.md` before applying this adapter.
2. Route via `scripts/router.py`: when an intent maps to this role, main agent reads the role SKILL.md first, then opens a specific sub-skill's `SKILL.md` (Chinese-native under `components/<role>/skills/<skill-id>/`).
3. **Own no `outputs/**` write authority**. `active_roots: []` and no `reserved_roots`. Sub-skill invocations write their `report.md` + `summary.html` (per `references/skill-catalog-contract.md`) to `outputs/skill-invocations/<t>-<skill-id>/`, which is an orchestrator-owned root, not this component's root. Design tokens or other design-system artifacts produced by sub-skills live under `artifacts/` inside that invocation directory.
4. **Do not write `.trellis/spec/frontend/**`, `.trellis/spec/frontend-project/**`, `.trellis/spec/guides/**`, `.trellis/spec/pomaster/**`, backend-to-frontend response content, or another component's directory** — design-system conventions belong to `frontend-hard-spec` 21-design-system-protocol, 22-theme-protocol, and 41-design-handoff-protocol. Native `trellis-update-spec` owns project code-spec review and the top-level thinking guides. Sub-skill invocations should write to `outputs/skill-invocations/<t>-<skill-id>/` per `skill-catalog-contract.md`.
5. Do not overlap with `what-frontend-coding-should-do (prepare)`'s `08_uiux-functional-spec.yaml`: the functional UI/UX spec remains provider-neutral and Frontend-owned; this role only produces visual/token/handoff artifacts, never functional page contracts.
6. Sub-skill scripts execute only after main-agent + user explicit confirmation. PR-1 seeds no sub-skills; PR-2 will populate the catalog.
7. Return a component receipt using `load_state: loaded` and one of `changed`, `already_current`, `no_relevant_impact` (default when no sub-skill was invoked), or `blocked`.

Do not modify Trellis workflow, `.trellis/scripts/**`, or any `trellis-*` skill.
