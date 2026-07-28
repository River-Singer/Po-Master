# what-designer-should-do adapter

Use for pre-development visual design and design handoff work: prototype-to-tokens extraction, brand/visual guidelines, design system tokens, theme factories, and canvas-based static design assets.

1. Read the complete `components/what-designer-should-do/SKILL.md` before applying this adapter.
2. Route via `scripts/router.py`: when an intent maps to this role, main agent reads the role SKILL.md first, then opens a specific sub-skill's `SKILL.md` (upstream) or `SKILL.zh.md` (Chinese shadow).
3. **Own no `outputs/**` write authority**. `active_roots: []` and no `reserved_roots`. Sub-skill outputs (tokens.json, design-system contract files, motion assets) belong to the invoking user's project under a project-relative `design-system/**` path chosen by the sub-skill; this component does not claim ownership of that root.
4. **Never write `.trellis/spec/**`** — design-system conventions belong to `frontend-hard-spec` 21-design-system-protocol, 22-theme-protocol, and 41-design-handoff-protocol.
5. Do not overlap with `what-frontend-coding-should-do (prepare)`'s `08_uiux-functional-spec.yaml`: the functional UI/UX spec remains provider-neutral and Frontend-owned; this role only produces visual/token/handoff artifacts, never functional page contracts.
6. Sub-skill scripts execute only after main-agent + user explicit confirmation. PR-1 seeds no sub-skills; PR-2 will populate the catalog.
7. Return a component receipt using `load_state: loaded` and one of `changed`, `already_current`, `no_relevant_impact` (default when no sub-skill was invoked), or `blocked`.

Do not modify Trellis workflow, `.trellis/scripts/**`, or any `trellis-*` skill.
