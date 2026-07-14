---
name: what-frontend-coding-should-do
description: Compile BP or product-blueprint evidence into implementation-ready enterprise Web slices, maintain a self-contained frontend product anatomy manual, and prepare frontend-to-backend handoffs. Use for new or changed Web features, frontend maintenance or refactors, API-affecting frontend work, repository fact refreshes, and pre-commit anatomy/handoff review; keep UI/UX providers optional and keep coding rules in the governance provider rather than the product manual.
---

# Frontend delivery component

Build and maintain project facts; do not publish engineering rules. Treat the governance provider selected by PoMaster as the normative source. Treat BP, product decisions, API contracts, design evidence, repository state, runtime observations, and tests as separate authorities.

## Run the workflow

1. Read [workflow.md](references/workflow.md) and classify the task as `new-feature`, `existing-feature-change`, `bug-fix`, `ui-only-review`, or `spike`.
2. Read [evidence-model.md](references/evidence-model.md). Extract atomic facts with source, status, confidence, applicability, and owner where confirmation is needed. Never promote repository observations or design suggestions into product truth.
3. Compile only the affected enterprise Web slice. Stop formal implementation when required product, permission, API, or acceptance facts are unresolved. Record the gap and allowed work instead of guessing.
4. For design work, use [design-provider-contract.md](references/design-provider-contract.md). A project design system, prototype, human input, or another provider is sufficient. Read [optional-uiux-pro-max-adapter.md](references/optional-uiux-pro-max-adapter.md) only when that optional provider is actually available and useful.
5. Consume the applicable semantic IDs supplied by the governance provider. Do not copy its protocols into this component or into project outputs.
6. Scan repository facts with `scripts/scan_frontend_facts.py`; review candidates before applying them. Code proves current repository state, not intended behavior.
7. Initialize or merge the sidecar maintenance source with `scripts/update_anatomy_sources.py`. Read [anatomy-manual-contract.md](references/anatomy-manual-contract.md) before changing its schema or narratives.
8. Render `outputs/FRONTEND-ANATOMY.md` with `scripts/render_frontend_anatomy.py`. Never edit that generated file directly.
9. When frontend work requires backend collaboration, read [backend-handoff-contract.md](references/backend-handoff-contract.md) and maintain only `outputs/handoffs/frontend-to-backend/**`.
10. Before handoff or PoMaster maintain completion, run `scripts/validate_frontend_anatomy.py --check-generated` and apply [maintenance-validation.md](references/maintenance-validation.md). Update only affected facts and keep stable IDs.

## Command contract

Run commands from the consumer project root. All scripts use only the Python standard library and accept JSON-compatible YAML (`.yaml` files containing valid JSON).

```text
python <component>/scripts/scan_frontend_facts.py --project-root . --output <candidate.json>
python <component>/scripts/update_anatomy_sources.py --project-root . --init
python <component>/scripts/update_anatomy_sources.py --project-root . --init --confirm
python <component>/scripts/update_anatomy_sources.py --project-root . --patch <reviewed-patch.json> --confirm
python <component>/scripts/render_frontend_anatomy.py --project-root .
python <component>/scripts/validate_frontend_anatomy.py --project-root . --check-generated
```

`update_anatomy_sources.py` is dry-run unless `--confirm` is supplied. Rendering validates staged content first, writes through a temporary file, replaces atomically, and leaves the previous valid manual untouched on failure. Identical input produces identical bytes and does not rewrite the output.

## Stop conditions

Stop or narrow the allowed scope when an authoritative source conflicts, a required fact remains `gap`/`conflict`, a baseline API lacks its accountable owner or version, a generated file was edited directly, or validation reports secrets, absolute machine paths, broken verified coordinates, duplicate IDs, or normative engineering language.

Do not let a missing UI/UX provider block repository scanning, anatomy maintenance, backend proposal preparation, or non-design implementation. Do not let a proposal or mock pass Backend Ready.

## Output ownership

Write only:

- `outputs/frontend-anatomy/**` as the sole editable anatomy source;
- `outputs/FRONTEND-ANATOMY.md` as the generated human handoff;
- `outputs/handoffs/frontend-to-backend/**` as the directional collaboration package;
- task-local evidence or receipts assigned by PoMaster.

Do not write `.trellis/spec/**`, the opposite handoff direction, another component directory, or Trellis lifecycle files. Project spec review remains the native `trellis-update-spec` responsibility.
