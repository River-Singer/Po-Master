# Workflow

## Phase contract

1. **Route** — classify the work and identify the affected feature IDs. Do not create a new ID until existing route, symbol, API, acceptance, and feature indexes have been searched.
2. **Intake** — read only the current Trellis task, selected specs, relevant BP/product decisions, affected code, active API contract, design evidence, and tests.
3. **Compile** — express the affected vertical slice: actor, trigger, observable outcome, included/excluded scope, routes, states, fields, actions, permissions, API dependencies, acceptance IDs, and unresolved facts.
4. **Ready** — record Blueprint, UI/UX, Frontend, and Backend readiness separately. A gate is `pass`, `fail`, or an explicitly owned and expiring `exception`.
5. **Design** — obtain provider-neutral design evidence when the slice changes layout, interaction, states, accessibility behavior, or visual semantics. Normalize provider output; reject inventions and platform mismatches.
6. **Plan and implement** — consume the governance provider's selected semantic IDs, search reuse points, map impact, and implement through the host Trellis workflow.
7. **Reconcile** — compare BP/product intent, contract, repository, runtime, and tests. Keep conflicts visible.
8. **Maintain** — update only impacted anatomy sidecars and frontend-to-backend handoffs, render the same manual, validate, and return a component receipt to PoMaster.

## Change modes

- `new-feature`: create one stable feature record after duplicate search; begin unresolved API/design facts honestly.
- `existing-feature-change`: locate and update the existing record in place; preserve IDs and confirmed narrative.
- `bug-fix`: record the observed mismatch, authoritative expected behavior, root cause, changed coordinates, and regression evidence. Do not turn the bug into a new baseline.
- `ui-only-review`: produce design evidence and Web validation without inventing product or API facts.
- `spike`: isolate candidate work; never render it as current or confirmed behavior.

## Enterprise Web review surface

For affected slices, verify actual behavior for semantic HTML, keyboard reachability, focus return, hover/focus/disabled states, URL restoration, target browsers, responsive breakpoints, zoom, long text/i18n, dense tables, loading/empty/error/permission/conflict states, and accessibility evidence. Record observed coverage or a gap; do not copy this list into the anatomy manual as a coding rule.

## Recovery

Resume from persisted task and output artifacts, not chat memory. Re-check versions or hashes of changed upstream evidence. Invalidate only downstream facts that depended on changed evidence. Preserve stable IDs and human-authored narratives; never generate a parallel manual.

