# what-architect-should-do adapter

Use for pre-development architecture judgement: repository structure audits, framework/technology-stack selection, ADR authoring, and pre-frontend-Prepare technical assessment scoped to architectural boundaries.

1. Read the complete `components/what-architect-should-do/SKILL.md` before applying this adapter.
2. Route via `scripts/router.py`: when an intent maps to this role, main agent reads the role SKILL.md first, then opens a specific sub-skill's `SKILL.md` (Chinese-native under `components/<role>/skills/<skill-id>/`).
3. **Own no `outputs/**` write authority**. `active_roots: []` and no `reserved_roots`. Sub-skill invocations write their `report.md` + `summary.html` (per `references/skill-catalog-contract.md`) to `outputs/skill-invocations/<t>-<skill-id>/`, which is an orchestrator-owned root, not this component's root.
4. **Do not write `.trellis/spec/frontend/**`, `.trellis/spec/frontend-project/**`, `.trellis/spec/guides/**`, `.trellis/spec/pomaster/**`, backend-to-frontend response content, or another component's directory** — universal frontend baseline stays under `frontend-hard-spec` + native `trellis-update-spec`. Native `trellis-update-spec` owns project code-spec review and the top-level thinking guides. Sub-skill invocations should write to `outputs/skill-invocations/<t>-<skill-id>/` per `skill-catalog-contract.md`.
5. Sub-skill scripts execute only after main-agent + user explicit confirmation. Router output carries `execution_hint: manual_invoke_only`; adapter never invokes sub-skill scripts autonomously.
6. Do not synthesize BP truth or backend contract responses. This role reads BP/frontend/backend state as context; it never writes into their owned roots.
7. Return a component receipt using `load_state: loaded` and one of `changed`, `already_current`, `no_relevant_impact` (default when no sub-skill was invoked), or `blocked`.

Do not modify Trellis workflow, `.trellis/scripts/**`, or any `trellis-*` skill.
