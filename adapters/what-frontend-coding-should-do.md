# what-frontend-coding-should-do adapter

Use for enterprise Web frontend preparation, implementation handoff, existing-feature maintenance, code-anatomy review, or frontend-to-backend contract work.

1. Read the complete `components/what-frontend-coding-should-do/SKILL.md` before applying this adapter.
2. Consume normative frontend protocol semantic IDs from the selected Governance Provider; never copy protocol正文 into the component or its project outputs.
3. Accept BP business semantics without requiring pages, routes, layout, or UI states. Generate Frontend-owned planned page candidates and provider-neutral UI/UX proposals from business tasks and constraints. Project-specific UI implementation details and page contracts go into `outputs/frontend/10_planned/08_uiux-functional-spec.yaml` and the generated `FRONTEND-IMPLEMENTATION-BRIEF.md`. Reject page-rich BP by default; explicit legacy compatibility never promotes those hints above non-authoritative `proposed`.
4. Keep Design Providers optional and provider-neutral. `08_uiux-functional-spec.yaml` is always required; missing `ui-ux-pro-max` only leaves unsupported visual decisions as gaps and does not remove the provider-neutral functional baseline.
5. Restrict v3 project writes to `outputs/frontend/**`, `outputs/handoffs/frontend-to-bp/**`, `outputs/handoffs/frontend-to-backend/**`, `.trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md`, and `.trellis/spec/guides/frontend/FRONTEND-ANATOMY.md`. Custom writer outputs must be project-relative and pass the shared output-path policy. Treat v1/v2 roots as migration-only content.
6. Maintain v3 handoff source through `manage_frontend_backend_source.py`; compile the proposal contract, candidate OpenAPI 3.1 document, Markdown, and receipt from the shared normalized model. Ordinary safe YAML is accepted, while generated machine documents remain canonical JSON-compatible YAML.
7. Keep architecture dimensions independent and project-scoped. Repository observation is evidence, never an automatic FSD/BFF/REST/GraphQL or other architecture bundle.
6. Route explicitly: `prepare` consumes only the authoritative BP blueprint/delta and writes planned machine sources plus `FRONTEND-IMPLEMENTATION-BRIEF.md`; `maintain` consumes the task/diff and real repository, API, test, and runtime evidence and may then update verified sources plus `FRONTEND-ANATOMY.md`.
7. Never generate a final Anatomy from planned sources, generated Markdown, filenames alone, or chat memory. Static discovery remains `DISCOVERED`; only reviewable evidence may promote a coordinate to `VERIFIED`. `FRONTEND-ANATOMY.md` is a deterministic compiled view, never a direct edit target.
8. Keep the backend handoff as an independent parallel lane. A current proposal permits `contract-first-parallel` frontend implementation; missing backend baseline or integration evidence blocks P6 integration/release, but does not erase P3 frontend code completion. Every frontend closeout must still produce a same-task/same-review-range handoff receipt, including `no_relevant_impact`.
9. Preserve the v3 gates P0–P7. P4 handoff current and P5 Anatomy current are required for P7 documentation closeout; P6 integration/release readiness remains orthogonal. Bind authorization and maintenance to blueprint hash, task ID, review range, and source digests.
10. Load frontend-hard-spec only at governance sync or implementation. It owns universal code rules; this component must not reproduce code conventions or directory conventions in product/anatomy output.
11. Return a component receipt using `load_state: loaded` and one of `changed`, `already_current`, `no_relevant_impact`, or `blocked`.
12. Treat `10_action-responsibility-matrix.yaml` as the page/scene/action/acceptance denominator, not modules or handoff index. A backend handoff and P2 require exact current matrix bindings.
13. Scan production-reachable UI content into `07_ui-content-truth-map.yaml` with the selected package-pinned React JSX/TSX or Vue 3 SFC tree-sitter adapter. One completed closure selects one extractor profile; mixed React/Vue closures, missing or mismatched parsers, and unresolved dynamic/component/slot boundaries fail closed.
14. Generate the independent machine/Markdown predevelopment confirmation and bind P2 to its semantic hash and exact bytes. Later mark/reconcile/closeout must revalidate the receipt.
15. Prefer root `scripts/pomaster.py prepare|maintain|closeout|rebind|takeover|status|recover` for one dry-run/confirm boundary and the current-state projection. Root maintenance classifies reviewed paths first and may combine BP, Frontend, and Backend planners in one journaled transaction; each component retains exclusive ownership of its payloads.
16. Preserve the stable Frontend subject and append-only event chain across task-only provenance advances. Authority changes require explicit `rebind`; legacy/untrusted state requires `takeover`, which starts a new trusted genesis and does not retain an unverified claimed tip as `previous_event_id`. Evidence/content/event/CAS conflicts remain fail-closed.

Do not write `.trellis/spec/frontend/**`, `.trellis/spec/backend/**`, `.trellis/spec/guides/*.md`, `.trellis/spec/guides/GUIDES-GOVERNANCE.md`, `.trellis/spec/guides/product/**`, `.trellis/spec/guides/backend/**`, `.trellis/spec/guides/pomaster/**`, `.trellis/spec/pomaster/**`, backend-to-frontend response content, Trellis lifecycle files, or another component's directory. The `.trellis/spec/guides/frontend/` subdirectory is component-owned per the reference contract; every other subtree of `.trellis/spec/**` is off-limits. Read a receiver response only to report effective readiness; never mutate or mirror it into frontend-owned source.

## audit-spec-intrusion action (stage 1)

Before P7 closeout, `what-frontend-coding-should-do` MUST run
`python pomaster/scripts/audit_spec_intrusion.py --project-root <root>
--component-owner what-frontend` and evaluate exit code:

- exit 0: proceed to closeout.
- exit 1 (warnings): report warnings to main agent; closeout proceeds only after
  main agent explicit acknowledgement.
- exit 2 (hard-fail): closeout BLOCKED. Component owner must remove offending
  content from `.trellis/spec/**` (see GUIDES-GOVERNANCE.md §3 forbidden list)
  and re-run before closeout can proceed.

The audit scans `.trellis/spec/frontend/**` and `.trellis/spec/guides/frontend/**`
per this component's authority scope. Detection patterns are hard-coded per
GUIDES-GOVERNANCE.md §3; extending them requires code + structure migration.
The audit is a **contract-level check** enforced through the component's
closeout SOP (SKILL.md maintain step 7.0); pomaster does not intercept file
writes at runtime.
