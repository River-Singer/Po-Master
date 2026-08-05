---
name: what-frontend-coding-should-do
description: Prepare and maintain enterprise Web frontend delivery from one authoritative BP blueprint. Use `prepare` before implementation for technical assessment, BP conflict feedback, provider-neutral UI/UX, implementation planning, frontend-hard-spec selection, and parallel frontend-to-backend proposals. Use `maintain` after the first implementation and every later frontend change to reconcile real code/API/test/runtime evidence, synchronize the backend handoff, and compile a precise self-contained FRONTEND-ANATOMY.md. Also use for adoption, refactors, API-affecting work, v1/v2 migration, and pre-closeout frontend knowledge review.
---

# Frontend preparation and code-anatomy maintenance

Convert BP business meaning into an implementable frontend plan, then keep the real frontend's product-operation and code map current. Do not merge these two times: before code, produce a plan; after code, produce verified anatomy. UI implementation details and project-specific page contracts belong in the pre-development planned sources (`outputs/frontend/10_planned/08_uiux-functional-spec.yaml` and `.trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md`), not in BP or frontend-hard-spec.

## Choose one mode

Read [workflow.md](references/workflow.md), then state the selected mode.

### `prepare`

Use before implementation or when an authoritative BP delta changes intended behavior.

Input is only the approved/effective, version/hash-bound BP blueprint plus accepted BP decision deltas. Do not reconstruct intent from raw interviews, chats, spreadsheets, tickets, mocks, or repository code. `what-bp-should-do` owns heterogeneous source normalization and missing business logic; this skill starts from its formal blueprint and reports only development/technical conflicts back to BP.

1. Validate P0 BP authority and hash binding.
2. Run the complete technical audit. Classify findings as Frontend engineering decisions, BP questions, backend dependencies, or blockers.
3. Compile the full dependency-ordered BP feedback list before asking anything. Ask the user whether to answer one stable-ID question at a time or provide one structured batch response. Do not treat an answer as BP truth until BP publishes a new baseline/delta.
4. Compile provider-neutral functional UI/UX, planned domain/process/page/state models, readiness, implementation slices, acceptance plan, and planned traceability into `10_planned`. An external design provider such as ui-ux-pro-max is optional and replaceable.
5. Start the backend handoff lane in parallel. Frontend owns only the proposal source and generated candidate views. The activated backend receiver records `needs-change/rejected/confirmed/baseline/changed` in its separate backend-to-frontend lane; Frontend may read that response but never copy backend authority into new proposal source.
6. Finish prepare at P1 only. Then let the user select `integrated` or `contract-first-parallel`, inject the selected frontend-hard-spec semantic IDs into the current Trellis task, and run lifecycle `authorize` as the only formal P2 transition.
7. Reconcile the page/scene/action/acceptance denominator into `10_action-responsibility-matrix.yaml`, resolve every action to exactly one explicit disposition, and generate the deterministic `11_predevelopment-confirmation.yaml` plus its one-page Chinese Markdown before asking for P2.

`prepare` may compile `FRONTEND-IMPLEMENTATION-BRIEF.md`. It must not create or refresh formal `FRONTEND-ANATOMY.md` without current verified implementation evidence.

Read as needed:

- [frontend-artifact-pipeline.md](references/frontend-artifact-pipeline.md) for the locked source/artifact tree.
- [product-engineering-compiler-contract.md](references/product-engineering-compiler-contract.md) for BP→Frontend derivation.
- [blueprint-feedback-loop.md](references/blueprint-feedback-loop.md) for dialog/batch feedback.
- [design-provider-contract.md](references/design-provider-contract.md) for provider-neutral UI/UX; read [optional-uiux-pro-max-adapter.md](references/optional-uiux-pro-max-adapter.md) only when that provider is available and useful.
- [backend-parallel-handoff.md](references/backend-parallel-handoff.md) for the parallel contract lane.
- [evidence-model.md](references/evidence-model.md) for authority and state promotion.

Typical commands, run from the consumer project root:

```text
python <component>/scripts/validate_frontend_delivery.py --project-root .
python <component>/scripts/manage_blueprint_feedback.py <subcommand> ...
python <component>/scripts/compile_frontend_technical_audit.py ... --output outputs/frontend/10_planned/03_technical-assessment.yaml [--confirm]
python <component>/scripts/compile_frontend_preimplementation.py --project-root . --blueprint-baseline <file> --technical-assessment <file> [--bp-feedback-register <file> --bp-decision-delta <file> --bp-delta-acceptance-receipt <file>] [--provider-overlay <file>] [--backend-contract <file> | --backend-not-applicable] [--implementation-mode integrated|contract-first-parallel] [--hard-spec-id <semantic-id>] [--confirm]
python <component>/scripts/compile_frontend_governance_factsources.py --project-root . [--blueprint-baseline <file>] [--confirm]
python <component>/scripts/compile_frontend_page_composition.py --project-root . [--blueprint-baseline <file>] [--confirm]
python <component>/scripts/compile_frontend_api_requirements.py --project-root . [--blueprint-baseline <file>] [--confirm]
python <component>/scripts/manage_frontend_backend_source.py --project-root . init ...
python <component>/scripts/manage_frontend_backend_source.py --project-root . audit
python <component>/scripts/manage_frontend_backend_source.py --project-root . reconcile [--confirm]
python <component>/scripts/compile_frontend_backend_handoff.py --project-root . --task-id <task> --review-range <range> [--confirm]
python <component>/scripts/manage_frontend_action_responsibility.py --project-root . init|audit|update|reconcile [--confirm]
python <component>/scripts/compile_predevelopment_confirmation.py --project-root . [--confirm]
python <component>/scripts/manage_frontend_lifecycle.py authorize ... --task-id <task> --trellis-task-dir .trellis/tasks/<task-dir> --hard-spec-id <semantic-id> --output outputs/frontend/10_planned/00_lifecycle.yaml [--confirm]
```

All component writers are preview/dry-run unless their explicit `--confirm` or legacy `--apply` flag is supplied. Preparation recomputes a technical-audit coverage receipt that hashes every complete assessment, then requires any external feedback register to match that assessment hash, exact question set, and immutable question fields. A terminal feedback state requires both the real BP-owned `blueprint-decision-delta` and the separately supplied `blueprint-delta-acceptance-receipt`; preparation validates the delta, rebuilds the receipt, and compares them before accepting the state. The register's own delta fields or a receipt without its delta are never sufficient. Preparation does not pass P2 and rejects `--authorization-ref`. V3 `authorize` is the only P2 transition: it binds `implementation_authorization.task_id` to the exact native Trellis `task.json.id`, then re-verifies every selected frontend-hard-spec semantic ID in both `implement.jsonl` and `check.jsonl`. Each context entry must use the PoMaster canonical protocol filename and byte-identical installed file below non-linked `.trellis/spec/frontend`. A prior preparation receipt, historical task context, renamed copy, or ID list alone cannot pass P2.

### `maintain`

Use after the first real implementation, after every later frontend task, and when adopting an existing frontend.

Input is the current task, explicit diff/review range, current repository revision, API usage, tests, build/browser/runtime evidence, and existing v3 sidecars. Never use chat memory as maintenance evidence.

1. Mark the authorized scope frontend-code-complete without claiming integration/release complete.
2. Scan affected implementation into discovered code/API/test/runtime candidates.
3. Reconcile candidates against evidence. Only reviewable file/symbol hashes and applicable contract/test/runtime evidence may become `verified`; record moved, missing, conflicting, and planned-but-unimplemented items as drift.
4. Scan all production route content sinks into `07_ui-content-truth-map.yaml`. The scanner selects the pinned React JSX/TSX or Vue 3 SFC AST adapter from the completed route closure; a mixed React/Vue render closure is rejected explicitly because one truth map records one extractor profile. Fixture/demo/research reachability, unknown semantic/source classification, false completion feedback, missing/mismatched parser dependencies, or an unresolved dynamic/component/slot boundary blocks P5/P7.
5. Reconcile actual API usage into the backend handoff. Emit a same-task/same-review-range receipt even for `no_relevant_impact`.
6. Compile `FRONTEND-ANATOMY.md` only from machine sources after the verified gate passes. The manual must be a Chinese, single-file, self-contained product operation and precise code dissection guide usable by a developer who did not join the project.
7. Emit the Anatomy lane receipt and run lifecycle `closeout`. P4 and P5 are required for P7. P6 integration/release remains independent and may stay blocked in contract-first-parallel work.

Before returning the closeout receipt (step 7 above), maintain MUST run
`audit-spec-intrusion` as a spec-hygiene checkpoint:

```text
python <pomaster>/scripts/audit_spec_intrusion.py --project-root . --component-owner what-frontend
```

Interpret the exit code:

- `0` — proceed with closeout.
- `1` — warnings only; report the finding list to the main agent and continue
  only after main-agent + user acknowledge each warning.
- `2` — hard-fail. Closeout BLOCKED. Remove the offending content from
  `.trellis/spec/frontend/**` or `.trellis/spec/guides/frontend/**`
  (see GUIDES-GOVERNANCE.md §3 禁写内容清单) and re-run the audit before
  closeout may resume. The audit itself does not modify spec files—remediation
  is the component owner's manual action.

Read as needed:

- [post-development-code-anatomy-contract.md](references/post-development-code-anatomy-contract.md) for scan/reconcile/compile rules.
- [anatomy-manual-contract.md](references/anatomy-manual-contract.md) for manual meaning and exclusions.
- [maintenance-validation.md](references/maintenance-validation.md) for lane order, receipts, and fail-closed behavior.
- [backend-parallel-handoff.md](references/backend-parallel-handoff.md) for actual-usage drift.
- [output-path-policy.md](references/output-path-policy.md) for writer boundaries.

Typical commands:

```text
python <component>/scripts/manage_frontend_lifecycle.py mark-code-complete ... --test-evidence <ref> --output outputs/frontend/10_planned/00_lifecycle.yaml [--confirm]
python <component>/scripts/scan_frontend_implementation.py --help
python <component>/scripts/reconcile_frontend_verification.py --help
python <component>/scripts/scan_ui_content_truth.py --project-root . scan --task-id <task> --review-range <range> --repository-revision <rev> --route-entry <tsx-or-vue> [--evidence <file>] [--confirm]
python <component>/scripts/compile_frontend_backend_handoff.py --project-root . --task-id <task> --review-range <range> [--no-relevant-impact] [--confirm]
python <component>/scripts/compile_frontend_anatomy.py --project-root . --apply --receipt-output outputs/frontend/20_verified/lane-receipts/anatomy/<task>.yaml
python <component>/scripts/manage_frontend_lifecycle.py reconcile ... --output outputs/frontend/10_planned/00_lifecycle.yaml [--confirm]
python <component>/scripts/manage_frontend_lifecycle.py closeout ... --task-id <task> --review-range <range> --anatomy-result outputs/frontend/20_verified/lane-receipts/anatomy/<task>.yaml --handoff-result outputs/handoffs/frontend-to-backend/sync-receipts/<task>.yaml --output outputs/frontend/20_verified/receipts/<task>.maintenance.yaml [--confirm]
```

## Enforce the four tracks and gates

- Planning: `intake → assessing → needs-bp | plan-ready → implementation-authorized`.
- Implementation: `not-started → in-progress → frontend-code-complete → verified | failed`.
- Backend contract: `not-applicable | proposal-drafting → proposal-synced → confirmed → baseline → integration-verified | drifted`.
- Anatomy: `absent | stale → reconciling → current | blocked`.

P0 validates BP; P1 plan; P2 authorization; P3 frontend code; P4 backend handoff; P5 Anatomy; P6 integration/release; P7 documentation closeout. P3, P5, and P6 are orthogonal. Never erase frontend completion because Backend is unfinished, and never claim release readiness from a proposal.

## Enforce page-composition governance before code

A page MUST NOT enter production development without a completed Screen Blueprint. The planner gate (fail-closed) now checks the page-composition layer (log-20260731):

- **Six global registries** (application-shell / page-template / page-anatomy / action-placement / navigation-transition) MUST exist and parse. `compile_frontend_page_composition.py` scaffolds them with canonical default content; the human fills project-specific owner/layout fields.
- **Screen Blueprint** per page: every page in `02_process-task-interface.yaml` MUST have a `screen-blueprints/<page-id>.yaml` with a non-TODO `template.id` and non-empty `regions`. The compiler derives one blueprint per page with states mapped from the process model; the human fills the template, regions, and actions.
- **API Requirement Registry**: MUST exist with at least one requirement. `compile_frontend_api_requirements.py` derives one requirement per Screen Blueprint action (command/query/file/async_task by action id). Only `ACCEPTED` requirements feed `frontend-backend-contract`.
- **Component Registry / Pattern Registry / Style Ownership Registry**: MUST exist. The governance factsources compiler scaffolds them; the human fills real entries and style-layer owners.

`mark-code-complete` must bind P3 to the review range and at least one explicit test evidence reference. When tests genuinely do not apply, pass `--test-evidence not-applicable:<reason>`; an empty waiver is invalid. Normal closeout must use the same `task_id` stored by authorization; adoption must bind its own task in verification reconciliation. Closeout reads the two persisted receipts only from the exact task-derived paths shown above and requires their parsed content to equal the supplied objects. It then recomputes the current Anatomy bytes/source/snapshot and backend contract/Markdown/source (including a persisted no-impact receipt). In-memory receipt dictionaries or plausible digest strings cannot pass. Missing, stale, edited, or scope-mismatched material blocks P4, P5, and P7. P7 records the non-self-referential `closeout_basis_sha256`; it never hashes a receipt that is still being assembled.

## Keep the Anatomy descriptive, not normative

Include product purpose, actors, operations, pages, states, permissions, recovery, actual data/state flow, backend use, exact project-relative files and stable symbols, API/schema coordinates, tests, runtime/build entry points, bidirectional impact, drift, and verification.

Exclude coding conventions, naming rules, directory conventions, frontend-hard-spec正文, generic tutorials, invented endpoints, machine-absolute paths, secrets, generated Markdown as input, and unverified claims. Current code paths are coordinates, not placement rules.

## Preserve authority and ownership

- BP owns business facts. Frontend owns derived plans, verified current frontend facts, and proposal source. Backend/API owners record approval only in the receiver-owned response lane. Repository evidence never rewrites BP truth.
- Frontend-hard-spec owns universal code rules and is loaded only for governance sync/implementation. Reference selected semantic IDs; do not copy its content into planned outputs or Anatomy.
- Use project-relative paths plus stable exported/semantic symbols. Line numbers require a matching revision/blob/file hash.
- Write only `outputs/frontend/**`, `outputs/handoffs/frontend-to-bp/**`, `outputs/handoffs/frontend-to-backend/**`, `.trellis/spec/guides/frontend/FRONTEND-ANATOMY.md`, and `.trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md`.
- Do not write `outputs/bp/**`, `.trellis/spec/frontend/**`, `.trellis/spec/backend/**`, `.trellis/spec/guides/*.md`, `.trellis/spec/guides/GUIDES-GOVERNANCE.md`, `.trellis/spec/guides/product/**`, `.trellis/spec/guides/backend/**`, `.trellis/spec/guides/pomaster/**`, `.trellis/spec/pomaster/**`, backend-to-frontend content, Trellis lifecycle files, or another component's directory.
- Projects that co-locate BP and frontend outputs (e.g. MASTer) may override the default ownership boundary by creating `.pomaster/output-roots.yaml` in the project root; the shared `output_path_policy.py` will load it before falling back to the component defaults.

Stop the affected slice for invalid BP authority, unresolved critical business meaning, non-waivable security/authorization/compliance/data-integrity ambiguity, generated-output conflicts, missing required evidence, or mismatched task/review/source digests. Preserve unaffected slices.

## Migrate legacy output

v1/v2 tools are compatibility-only. Preview then explicitly confirm v2 migration:

```text
python <component>/legacy/scripts/migrate_frontend_delivery_v2_to_v3.py --project-root . [--task-id <task> --review-range <range> --repository-revision <rev> --verified-at <ISO-8601>]
python <component>/legacy/scripts/migrate_frontend_delivery_v2_to_v3.py --project-root . [scope options] --confirm
```

The migration entrypoint is preserved for external consumer projects and now lives under `<component>/legacy/scripts/migrate_frontend_delivery_v2_to_v3.py`; the shorter path above is kept as documentation for the current CLI habit.

Archive legacy sources under `outputs/frontend/90_archive/v2`. A planned-only legacy Anatomy becomes stale and is removed from the formal path. Legacy VERIFIED claims are only migration candidates recorded in the pending lifecycle/report; migration must not write `20_verified` or promote their coordinates. Run fresh v3 `scan`, explicit evidence `reconcile`, and `maintain` before Anatomy can become current. Never maintain v1/v2 and v3 in parallel.

## Close out through PoMaster

Return a receipt with `changed`, `already_current`, `no_relevant_impact`, or `blocked`. `changed_outputs` lists only rewritten business delivery artifacts; generated lane/component receipt paths are reported separately as `metadata_outputs`. For PoMaster-orchestrated work, the sequence is:

```text
$pomaster maintain → trellis-update-spec → commit → trellis-finish-work
```

Direct Trellis work must invoke `$pomaster maintain` explicitly when frontend code or contracts may have changed. Do not modify, hook, wrap, or fork Trellis runtime.

The package-owned unified entrypoint is `python <pomaster>/scripts/pomaster.py --project-root . --task-id <task> --review-range <range> prepare|maintain|closeout|status|recover`. It is dry-run by default; the single root `--confirm` creates a journaled all-or-nothing commit, and `08_current-state.yaml` is committed last. A blocked summary begins with “本轮未完成” and keeps business scope, Frontend development, backend responsibility coverage, backend approval, integration, release, and documentation closeout separate.
