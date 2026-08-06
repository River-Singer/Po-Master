# what-tester-should-do adapter

Use for enterprise Web quality gates, test planning, coverage checks, eight-category acceptance (CODE / ARCH / SMOKE / BUSINESS / PERFORMANCE / SECURITY / COMPATIBILITY / NF), and hypothesis-driven debugging.

1. Read the complete `components/what-tester-should-do/SKILL.md` before applying this adapter.
2. Route via `scripts/router.py`: when an intent maps to this role, main agent reads the role SKILL.md first, then opens a specific sub-skill's `SKILL.md` (Chinese-native under `components/<role>/skills/<skill-id>/`).
3. **Own no `outputs/**` write authority**. `active_roots: []` and no `reserved_roots`. Sub-skill invocations write their `report.md` + `summary.html` (per `references/skill-catalog-contract.md`) to `outputs/skill-invocations/<t>-<skill-id>/`, which is an orchestrator-owned root, not this component's root. `quality-architecture-gate/scripts/create-report-output.mjs` already implements this layout.
4. **Do not write `.trellis/spec/frontend/**`, `.trellis/spec/backend/**`, non-owned `.trellis/spec/guides/**`, `.trellis/spec/pomaster/**`, backend-to-frontend response content, or another component's directory** — testing conventions belong to `frontend-hard-spec` 20-testing-protocol. Native `trellis-update-spec` owns top-level thinking guides and stable project knowledge. Sub-skill invocations should write to `outputs/skill-invocations/<t>-<skill-id>/` per `skill-catalog-contract.md`.
5. Sub-skill scripts execute only after main-agent + user explicit confirmation. This is enforced by `references/skill-catalog-contract.md`. Specifically:
   - `quality-architecture-gate/scripts/*.mjs` require Node.js + user confirmation before invocation; no automatic `npm install`
   - `debug-mode` will temporarily insert `#region DEBUG` blocks and write to `{project_root}/.claude/debug.log`; the sub-skill's own SKILL.md mandates cleanup of the instrumentation on completion
   - `replay-against-spec/scripts/replay.py` runs read-only over `.trellis/spec/**` and any existing `outputs/frontend/10_planned/10_action-responsibility-matrix.yaml`, then writes a checklist under `outputs/skill-invocations/<t>-replay-against-spec/`; it makes **no automatic verdict**—the main agent + user must replay each checklist entry against the current task's diff/repo before deciding `allow-closeout | block-closeout | needs-user-confirmation`. This skill is semantically **complementary** to `quality-architecture-gate` ARCH: ARCH checks structural violations (directory/dependency/public entry), `replay-against-spec` checks semantic violations (code vs spec MUST NOT / MUST / action-responsibility matrix consistency).
6. Do not overlap with `what-frontend-coding-should-do (maintain)`: this role governs **pre-release gates and in-flight debugging**; maintain governs **post-release Anatomy reconciliation**. The two must not run on the same review range simultaneously.
7. Return a component receipt using `load_state: loaded` and one of `changed`, `already_current`, `no_relevant_impact` (default when no sub-skill was invoked), or `blocked`.

Do not modify Trellis workflow, `.trellis/scripts/**`, or any `trellis-*` skill.
