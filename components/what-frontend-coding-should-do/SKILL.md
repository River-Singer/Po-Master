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
python <component>/scripts/compile_frontend_prototype_extraction.py --project-root . [--scaffold [--confirm] | --check]
python <component>/scripts/reconcile_prototype_denominators.py --project-root . [--check]
python <component>/scripts/compile_frontend_interaction_contracts.py --project-root . [--scaffold [--confirm] | --check]
python <component>/scripts/compile_frontend_page_spec.py --project-root . [--scaffold [--confirm] | --check]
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

`authorize` runs one unified gate set from the content gate registry (`scripts/frontend_gate_registry.py`, phase `authorize`): the 18 pre-development `validate_frontend_delivery` cross-checks, `fe.lc.high_risk_poc`, `fe.lc.design_baseline`, `fe.lc.design_decision_conflict`, and the six-gate pipeline (`fe.rgp.*`, including the New Entity audit that replays the ten-question evidence of every `created_via: new_entity_gate` row). Every blocking error is prefixed `[gate-id]`; opt-in gates are silent while their artifacts are absent; a gate that crashes blocks (fail-closed). The measurement gates (performance, observability, security, i18n, a11y) are code-check/maintain gates only.

After authorization, P2 currentness has exactly one verdict: `delivery_truth_contract.p2_authorization_verdict` (lifecycle origin -> receipt path and sha binding -> receipt currentness against the confirmation/matrix -> expiry -> optional task match). The installed write hook, `task.py start` planner gate, subagent gate, and root `maintain` all call it; only the explicit `P2_VERDICT_POLICY` differs (`write` = `AUTHORIZED`; `maintain` = `AUTHORIZED` or `EXPIRED`). `gates.P2.state: passed` alone is not authorization. A stale verdict means re-run `authorize` (maintain reports `MAINTAIN_REBIND_REQUIRED`); an unbound receipt means restore it or run explicit takeover.

Without an authoritative `predevelopment-consistency-report.yaml`, the confirmation's readiness matrix marks what the core artifacts cannot judge (component, state, data & API, runtime, quality, and delivery without slices) `UNASSESSED`, never a default `APPROVED`, with the `compile_frontend_readiness.py --project-root . --confirm` command as its blocker; per the owner ruling this is a visible warning that does not block P2 by itself, while an authoritative report still blocks on any non-`APPROVED` dimension.

New P2 receipts (`schema_version: 4`) bind the confirmation's **authorization** fingerprint (profile `frontend-p2-confirmation/2`: pages, responsibilities incl. deferred, copy samples, decisions, fine-grained scope) instead of its exact bytes. Progress data - unimplemented slices, readiness dimensions, the implementation-plan binding, raw confirmation/Markdown/matrix bytes - lives in `advisory_bindings` and is never compared, so marking a slice implemented keeps P2 authorized while a scope, responsibility, decision, page, or copy change still makes it stale. Schema 3 receipts are verified by the permanent v1 builder (exact bytes) and need one re-authorization after a progress change.

### `maintain`

Use after the first real implementation, after every later frontend task, and when adopting an existing frontend.

Input is the current task, explicit diff/review range, current repository revision, API usage, tests, build/browser/runtime evidence, and existing v3 sidecars. Never use chat memory as maintenance evidence.

1. Mark the authorized scope frontend-code-complete without claiming integration/release complete.
2. Scan affected implementation into discovered code/API/test/runtime candidates.
3. Reconcile candidates against evidence. Only reviewable file/symbol hashes and applicable contract/test/runtime evidence may become `verified`; record moved, missing, conflicting, and planned-but-unimplemented items as drift. A once-verified missing record stays blocking until it reappears or the verification evidence retires it explicitly (`retirements[]`, kind `missing_retired`, with reason, actor, and last anchor); retired records leave the sidecars and are kept only in the 06 retirement ledger.
4. Scan all production route content sinks into `07_ui-content-truth-map.yaml`. The scanner selects the pinned React JSX/TSX or Vue 3 SFC AST adapter from the completed route closure; a mixed React/Vue render closure is rejected explicitly because one truth map records one extractor profile. Fixture/demo/research reachability, unknown semantic/source classification, false completion feedback, missing/mismatched parser dependencies, or an unresolved dynamic/component/slot boundary blocks P5/P7.
5. Reconcile actual API usage into the backend handoff. Emit a same-task/same-review-range receipt even for `no_relevant_impact`.
6. Compile `FRONTEND-ANATOMY.md` only from machine sources after the verified gate passes. The manual must be a Chinese, single-file, self-contained product operation and precise code dissection guide usable by a developer who did not join the project.
7. Close every session with a recorded gap ledger (差距清单三件套, doc/pomaster-retrospective.md §二.6): (a) the task's `session-notes.md` stating which pages/components/registries this session actually finished, (b) refreshed `page-readiness-registry` readiness dimensions for touched pages, and (c) a current `outputs/frontend/30_generated/THREE-WAY-RECONCILIATION.yaml` from `reconcile_three_way.py --confirm`. Summary claims like "all pages are done" without machine evidence are forbidden; `pomaster.py maintain/closeout` emits non-blocking `session_gap_reminders` whenever the reconciliation is missing or older than the latest maintenance receipt.
7. Emit the Anatomy lane receipt and run lifecycle `closeout`. P4 and P5 are required for P7. P6 integration/release remains independent and may stay blocked in contract-first-parallel work.

Root `pomaster.py maintain` admits a verified facts change only as `evidence-advance`: pass `--frontend-verification-evidence <file>` (with `retirements[]` for records that are intentionally gone), an explicit `--actor`, and an explicit `--reason`. Without them the refusal names `reason_code: ADVANCE_EVIDENCE_REQUIRED`, the changed/missing IDs, and the exact command to rerun. A standalone scan/reconcile followed by maintain with the same evidence is accepted as `recompute-equal`; hand-edited sidecars are `TAMPER_SUSPECTED`; `takeover` of a healthy chain never advances facts.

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
- **Prototype extraction** (only when `design_baseline.baseline_source` is `prototype-derived`): both `prototype-ux-content-spec.yaml` and `prototype-visual-spec.yaml` MUST be complete. See the UX layer sections below.

`mark-code-complete` must bind P3 to the review range and at least one explicit test evidence reference. When tests genuinely do not apply, pass `--test-evidence not-applicable:<reason>`; an empty waiver is invalid. Normal closeout must use the same `task_id` stored by authorization; adoption must bind its own task in verification reconciliation. Closeout reads the two persisted receipts only from the exact task-derived paths shown above and requires their parsed content to equal the supplied objects. It then recomputes the current Anatomy bytes/source/snapshot and backend contract/Markdown/source (including a persisted no-impact receipt). In-memory receipt dictionaries or plausible digest strings cannot pass. Missing, stale, edited, or scope-mismatched material blocks P4, P5, and P7. P7 records the non-self-referential `closeout_basis_sha256`; it never hashes a receipt that is still being assembled.

## Use the UX layer model to locate governance

The five UX layers (Jesse James Garrett, *The Elements of User Experience*) are the knowledge frame for WHERE a frontend decision belongs. They are not five new documents: layer 1 is BP's, and layers 2–5 map onto artifacts that already exist. Use this table to find the owning factsource instead of inventing a new place to record a UX decision.

| Layer | Question it answers | Owning artifact | Owner |
| --- | --- | --- | --- |
| 战略层 Strategy | Why does this product/page exist, for whom, to what end? | `outputs/bp/**` (BP blueprint) | **BP, not this skill** |
| 范围层 Scope | What content and features exist? | `10_planned/08_uiux-functional-spec.yaml` | Frontend |
| 结构层 Structure | How is it organised; how does the user move through it? | `screen-blueprints/<page-id>.yaml` + `page-template-registry.yaml` + `navigation-transition-registry.yaml` | Frontend |
| 框架层 Skeleton | Where does each thing sit on screen? | `screen-blueprints/<page-id>.yaml` regions + `page-anatomy-registry.yaml` + `action-placement-registry.yaml` | Frontend |
| 表现层 Surface | What does it look like? | `style-ownership-registry.yaml` + the token chain (`token_source` → `token_generation_command` → `token_entry`) | Frontend |

Strategy is deliberately absent from `outputs/frontend/**`. A strategy-level question (who the user is, which business outcome a page serves) is a BP question and goes through the BP feedback loop; it is never settled by a frontend planned artifact.

Two consequences worth stating plainly. Scope/Structure/Skeleton decisions are **business-derived**: they come from BP and the process model, so they hold whether or not a prototype exists. Surface decisions are **baseline-derived**: they come from whatever `design_baseline.baseline_source` the project confirmed. That difference is why the two are governed separately, and why the next section splits prototype extraction in two.

## Extract a prototype into two artifacts, never one

A prototype (原型图) is design evidence, not a page spec. It MUST be compiled into a Screen Blueprint before code (log-20260731 §4); reading a prototype and writing code directly is forbidden.

PoMaster splits that compilation along the UX layers, into **two** independent outputs:

- `10_planned/prototype-ux-content-spec.yaml` — 范围层 + 结构层 + 框架层. What the prototype shows, how it is organised, where things sit.
- `10_planned/prototype-visual-spec.yaml` — 表现层. What it looks like, plus the one decision that matters most: `style_adoption`.

The split buys two properties that a single artifact cannot have at once:

- **Adopting the look is optional and explicit.** `style_adoption: copy | adapt | reference-only` is a declared enum. `reference-only` means the project keeps its own visual baseline and adopts none of the prototype's styling — a legitimate choice, but now a recorded one with a required `adoption_rationale`, so "we chose our own look" can never be confused with "we ignored the prototype". Under `copy`/`adapt` the extracted values MUST land in the project's `token_source` and reach CSS only through `token_generation_command`; writing prototype values into page-local CSS, or hand-editing the generated token entry, stays forbidden.
- **The UX content is never lost.** Every page carries a `missed_aspects_checklist` covering the fourteen things prototypes habitually omit: permission, error, loading, empty_data, concurrent_conflict, save_failure, partial_success, real_data_volume, keyboard_behavior, api_contract, audit, plus the PR-8a extraction-completeness trio `hidden_surfaces` (弹窗/抽屉/侧滑/页内视图全部登记为 surfaces) / `in_page_forms` (页内表单字段全进 form-governance) / `in_page_tables` (页内表格列全进 data-model grid 层). Each item MUST be `addressed: true` with a substantive `resolution` before the page is `READY`. A prototype's silence does not become the implementation's silence.

The gate is **conditional on the design baseline**, not on the presence of a file. It activates only when `style-ownership-registry.yaml` declares `design_baseline.baseline_source == "prototype-derived"`; for every other source (`skill-derived` / `framework-default` / `copied-css` / `design-system` / `manual`) it stays silent, because there is no prototype to extract. When it does activate, `validate_frontend_delivery.py` and P2 `authorize` both fail-closed on:

- either artifact missing;
- any Screen Blueprint page with no extraction record, or any extraction page with no Screen Blueprint (no silently skipped page, in either direction);
- any page not `READY`, or missing substance in any of the three layers;
- a framework-layer extraction that matches no registered page template — a prototype layout MUST land on a registered template, not free-form layout;
- a prototype element with no matching component and no `COMPONENT-GAP` record — the no-self-made-components rule is not waived by "the prototype drew it this way";
- any unclosed `missed_aspects_checklist` item;
- a declared page surface (`pages[].surfaces[]`) with an invalid `surface_type`, a duplicate id, or a non-page `surface_type` (`modal`/`drawer`/`in-page-view`/`swipe-panel`) without a substantive `entry_trigger` - a modal nobody opens is a dangling surface with no denominator to reconcile against (PR-8a Surface 一等化; the same judgment feeds the Conflict Gate);
- a DOM-feature/registration mismatch caught by the PR-8a denominator reconciliation whenever `prototype_ref` resolves to local HTML: surface DOM signatures (`<dialog>`, `role="dialog"`, class words modal/drawer/carousel/swiper/slider-panel/swipe-panel) vs registered surfaces of those signature types (modal ← dialog/role=dialog/class modal; drawer ← class drawer; swipe-panel ← class swiper/slider-panel/swipe-panel/carousel); form fields (`<input>`/`<select>`/`<textarea>`) vs form-governance field registrations; tables (`<table>`) vs data-model `grid_row` models - page-scoped, comment-stripped, and a mismatch is a blocker per missing feature. The counting reconciliation covers only surface types that HAVE a DOM signature; `in-page-view` (a page-internal view is a semantic judgment) is held by the `hidden_surfaces` checklist dimension and `page` by the coverage gate, so registering either never produces a counting blocker. Known noise is closed only by explicit `denominator_exceptions` (feature_type + count + reason, fail-closed against over-exemption; no whole-class waiver);
- `style_adoption` undeclared, or `copy`/`adapt` whose `token_chain_ref` does not match the project's declared token chain;
- the two artifacts citing different prototypes, or citing a prototype other than the confirmed `design_baseline.source_ref`.

`compile_frontend_prototype_extraction.py --scaffold --confirm` derives both skeletons from the existing Screen Blueprints, pre-seeded with the full checklist at `addressed: false` and an empty per-page `surfaces: []` skeleton. The scaffold deliberately fails its own gate: it never invents extraction content, and on re-run it is merge-preserving - an existing file keeps every human-filled field and only gains checklist aspects the current gate requires but the file lacks (a legacy eleven-aspect file gains exactly the three PR-8a aspects, unaddressed); a file needing nothing stays byte-identical. Surface-layer extraction SOP lives in the designer role's `visual-design-execution-pack` sub-skill.

The denominator reconciliation is also runnable on its own - `reconcile_prototype_denominators.py --project-root . --check` - and the compiler's `--check` invokes it automatically whenever HTML is present, so one entry point runs the whole prototype gate. Without local HTML (URL refs, spec-derived baselines, missing files) both the reconciliation and the compiler behave exactly as before (PRD 12.3: no opt-in HTML, zero change).

## Declare interaction triggers for every action

PoMaster governs actions, slots, navigation, and visual states, but the gesture that fires an action (click / double-click / hover / focus / drag / select / ...) is a separate layer that MUST be declared once a project adopts it. Not every component supports every interaction - but the supported subset, and what each triggers, must be defined rather than left implicit. This closes the gap between the user's gesture and the action->API edge the state-machine and side-effect graphs already model.

`interaction-contract-registry.yaml` binds a `trigger.type` (closed enum: click / double-click / hover / focus / blur / select / drag / drag-select / drop / context-menu / keydown / keyup) to an `action_id` and the `api_requirement_ids` it calls, scoped to a page and component. Adoption is **opt-in via file presence**: the gate is silent when the registry is absent (existing projects are not retroactively blocked) and fail-closed once a project creates it. `compile_frontend_interaction_contracts.py --scaffold --confirm` derives one entry per Screen Blueprint action with the trigger left as a TODO - the scaffold never invents which gesture triggers an action, so it deliberately fails its own gate until a human fills it.

When adopted, the gate (validator + P2 `authorize`) fail-closes on: any Screen Blueprint action with no interaction binding; any interaction whose `action_id` or `api_requirement_ids` do not resolve; any interaction not `APPROVED`/`CONDITIONAL`; an invalid or TODO `trigger.type`; and a keyboard-exclusive gesture (`drag` / `drag-select` / `hover` / `context-menu` / `drop`) without a `keyboard_equivalent` (protocol 23). Protocol 30 (data-grid) makes this a MUST for grids - the canonical row-click / double-click / drag-select component.

## Give every page a development-ready spec (PAGE_SPEC_READY)

The macro governance (registries, interaction contracts, prototype extraction) is project-level or per-concern. The page-level aggregation layer gives each page a single "development-ready" gate and a human-readable spec, so a developer or coding agent sees - per page - what to build, which components, which states, which APIs, before code. This fills the gap between the machine-readable `screen-blueprint.yaml` (too low-level) and the task-level `FRONTEND-IMPLEMENTATION-BRIEF.md` (too coarse).

Two artifacts (opt-in via file presence, like prototype-extraction and interaction-contracts):

- `10_planned/page-readiness-registry.yaml` - machine-readable §18 readiness (single file, one entry per page, booleans + IDs only; no real repo paths, so it respects the planned-only constraint). Readiness values are **three-state (boolean|null)**: `null` = not_applicable (e.g. `scene_denominator_complete` has no machine source; `interaction_complete` when interaction governance not adopted) - null does NOT block READY; READY requires every NON-NULL dimension True. 6 of the 12 dimensions are **derived** by `compile_frontend_page_spec.py`: composition (screen-blueprint), interaction (tri-state: null if registry absent, False if adopted-but-uncovered, True if covered), component (region demand vs component-registry), api (blueprint `page.api_requirements` status=ACCEPTED + contract_id bound, query/export judged separately), data (data-model-registry by page_id, fields non-TODO + §6 field明细 rendered with non-TODO content), state (state-ownership-matrix by page_id, owner + lifecycle assigned, page.states covers expected = template expected_states ∪ action/API-inferred states). The remaining 6 (business/scene_denominator/permission/nonfunctional/test_material/implementation_boundary) have no machine-derivable source -> null/False for human attest. An **attest cross-check** gates: a human-attested True dimension must be backed by a non-TODO page-spec MD section (or its factsource), preventing false attestation.
- `30_generated/page-specs/<page-id>.md` - compiled human-readable MD view rendering the FULL template skeleton (§0-§20 + 附录A/B/C) so a developer/AI never sees a section gap. §4/§5/§6/§7/§8 **bind real stable IDs** from the existing registries (§4 interaction-contract-registry by page_id -> action→INTERACTION binding, not-adopted note when absent; §5 component demand vs component-registry; §6 data-model-registry by page_id + per-model field明细 from field-semantic-registry; §7 the page's own `page.api_requirements`; §8 state-ownership-matrix by page_id) - rendered as ID tables, never the factsource body (per template 附录B "只引用/绑定 ID"). Pages with no rows keep an honest TODO placeholder + a "no entries" note (§0 anti-臆想: bind data that exists, never fabricate). The MD carries the real repo paths §14 needs (which `10_planned` forbids) because it lives at `30_generated`, not `10_planned`.

Adoption is **opt-in via file presence**: the gate is silent when the registry is absent (existing projects not retroactively blocked), fail-closed once a project creates it. `compile_frontend_page_spec.py --scaffold --confirm` derives one registry entry per Screen Blueprint page (status `DRAFT`, booleans derived where machine-derivable) + renders the MD view. The scaffold is merge-preserving: it never clobbers a human-set status or non-derived boolean. The gate checks **coverage** (every Screen Blueprint page has an entry) and **final_status** (READY/CONDITIONAL) - it does NOT re-implement the 11 existing P2 collectors.

§14 absorbs the orphan `implementation-boundary-plan` factsource (schema existed, no producer/consumer). The BRIEF's per-page section simplifies to a TOC pointing at the page-spec MDs when the registry is adopted.

## Readiness dimensions: machine-derived vs human-attested

`compile_frontend_readiness.py` evaluates 10 predevelopment dimensions. Most are now machine-derived from existing `10_planned` factsources:

- **scope** — `screen-scene-action-denominator` / `process-task-interface-model`.
- **screen** — `screen-scene-registry` / `uiux-functional-spec`.
- **state** — `state-ownership-matrix` + `state-machine-registry` + `side-effect-graph`.
- **data_api** — `api-requirement-registry` + `data-model-registry` + `field-semantic-registry`.
- **runtime** — `runtime-capability-envelope` derived from detected frontend targets (`web`/`h5`) and `tsconfig.json`.
- **delivery** — `frontend-implementation-plan` slices.
- **consistency** — derived from the worst status of the other 9 dimensions (self-referential report would otherwise deadlock).

Three dimensions require explicit human attestation because they encode judgments that cannot be inferred from upstream artifacts:

- **decision** — `decision-closure-register` is scaffolded from `engineering-decision-log` but each decision must be walked to `APPROVED` (or `SUPERSEDED`) by the accountable owner.
- **component** — `component-selection-register` is auto-populated from Screen Blueprint demand. Default-library components are auto-`APPROVED`; everything else surfaces as `REVIEW_READY` and must be walked to `APPROVED` (high-risk components require `POC_PASSED`). Unregistered references become `component_gaps` via `compile_frontend_component_gaps`.
- **quality** — `test-fixture-plan` fixtures must be walked to `APPROVED` by the tester role.

Workflow: run `compile_frontend_governance_factsources.py --confirm` first (it produces decision-closure-register, runtime-capability-envelope, and the auto-populated component-selection-register), then `compile_frontend_readiness.py --confirm`. The fail-closed blocker messages now include the artifact path, the blocking field, and the producer/approver hint when a dimension is not APPROVED.

After changing these producers, republish the trusted mirrors so consumer projects do not run stale scripts:

```text
python pomaster/scripts/publish_skill.py --destination .agents/skills/pomaster
python pomaster/scripts/publish_skill.py --destination .claude/skills/pomaster
```

Always run dry-run first; the publisher retries WinError 5/32/33 automatically.

## Judge the existing truth before writing governance docs (NO-OP is success)

Before any document write or development authorization, judge whether the EXISTING governance facts still hold and suffice for THIS task (Existing Truth Gate, PR-3 / PRD chapter 5). SATISFIED is a first-class success result (NO-OP): development proceeds, governance-document mutation is denied, and the persisted report is the durable receipt — across sessions one can tell "judged and sufficient" from "never judged".

- Report: `outputs/frontend/10_planned/existing-truth/<task-id>.yaml` (factsource F6; schema `references/schemas/existing-truth-report.schema.json`). Every judgment carries `{judgment_id, subject, verdict, source: machine|ai, evidence[], ack}`; the verdict vocabulary is NOT redefined here — it is read from `pomaster/references/decision-vocabulary.yaml` (F1) and a drift fails closed.
- Machine checks (source=machine, deterministic, localized reads only — never a repo scan): page-readiness five-state mapping (any dim false → GAP; null → UNCERTAIN; all true + READY → SATISFIED), gap-checklist `not_filled` items (→ GAP), and stack-baseline `revisit_triggers` matching against the requirement text (a hit → EVOLUTION_REQUIRED *candidate* with ACR routing text, S8; a trigger that cannot be matched leaves an ai UNCERTAIN slot with `todo_confirm` — the AI must not invent semantics, S6).
- Mutation Permit (F7) is EMBEDDED in the report as a projection (never an independent file): type auto-derived from the aggregate (SATISFIED→NONE / GAP→LIMITED with `scope.allowed` = the gap objects / CONFLICT→CORRECTION / EVOLUTION_REQUIRED→EVOLUTION / UNCERTAIN→NONE). Aggregate precedence is pinned: CONFLICT > EVOLUTION_REQUIRED > UNCERTAIN > GAP > SATISFIED (empty → UNCERTAIN, never fabrication).
- Tiered ack (decision D6): machine judgments are auto-effective; ai judgments start `pending` and need the lane owner's `--ack` before the report is `effective`. A pending ack is legal (does not fail `--check`) but a not-effective SATISFIED never activates the hook's NO-OP denial (S6 mirror protection). `--check` fails closed on missing evidence, evidence citing files that do not exist, verdicts outside the vocabulary, aggregate/permit inconsistencies, and ack-rule violations; it also reports `pending_acks` as the auditable view (drift-register integration is deferred — the verification lane's drift producer has no natural pre-development slot).
- Write gate: when the ACTIVE task's report is effective with `permit.type=NONE` + `overall_verdict=SATISFIED`, the `frontend-write-gate.py` hook denies `outputs/**` writes (anti drive-by governance, S5); with `LIMITED`, it denies outputs writes outside `permit.scope.allowed`. Missing report → allow. An adopted but unparseable report denies writes to `outputs/**` and protected source roots (fail-closed, P3-10); other targets stay fail-open. The hook also judges `Bash` commands: their write targets (`>`, `>>`, `tee`, `sed -i`, `cp`/`mv`, `Set-Content`/`Out-File`) are gated like Edit/Write targets, and a Bash write into `outputs/**` additionally needs P2 `AUTHORIZED`.

```text
python <component>/scripts/evaluate_existing_truth.py --project-root . --task <task-id> --evaluate [--requirement "<需求 delta 文本|文件路径>"] [--pages PAGE.A,PAGE.B] [--lane frontend]
python <component>/scripts/evaluate_existing_truth.py --project-root . --task <task-id> --check
python <component>/scripts/evaluate_existing_truth.py --project-root . --task <task-id> --ack <judgment-id> --by <ack 人/lane>
```

`--check` re-reads every `source: machine` evidence item by value: a scalar `field` (`key` or `list[ID]` path) whose current file value differs from the recorded `value` - or no longer exists - fails the check until the report is re-evaluated; aggregate summaries (`list[]`, `list[k=v]`, `…=value`) and matched-subset lists are not field values and are not re-read.

Re-running `--evaluate` is merge-preserving: ai judgments, acks and the `ack_policy` header are human content and survive; machine judgments refresh with the facts. This gate feeds (does not replace) the P0-P2 planning gates — its inputs are the existing factsources, its output feeds the P2 authorization decision (PR-4 wires it into the six-gate pipeline).

## Prove REUSE before registering a NEW entity (New Entity Gate + six-gate pipeline)

Before registering a new governance entity (component / api / domain / feature / store / permission), run it through the New Entity Gate ten questions (PR-4 / PRD chapter 0 S1): ① Existing Search ② Semantic Difference ③ Behavioral Difference ④ Lifecycle ⑤ Permission ⑥ State ⑦ Contract ⑧ Why Variant-Config-Composition Cannot Solve ⑨ Duplication Risk ⑩ REUSE-EXTEND-NEW conclusion. S1 interception is machine-enforced: when ②③⑤ are all NONE (or missing) with no evidence — presentation-only difference — the claimed NEW is DENIED with REUSE+VARIANT guidance citing the most similar existing entity (`[新建]` / `[+]` / `[+新建]` are three presentations of one component, not three components).

- Registries (F5, decision D7 — unified schema `references/schemas/entity-registry.schema.json`, one file per dimension, opt-in by file presence): `outputs/frontend/10_planned/entity-registry/{apis,domains,features,stores,permissions}.yaml`. An entry carries `{id, name, dimension, owner_lane, status, summary, created_via: new_entity_gate|seed|migration, ten_question_record?}` (dimension-specific fields allowed; the full ten-question record is REQUIRED on `created_via: new_entity_gate` entries). A proposal for a dimension whose registry file does not exist fails closed with build-the-registry-first guidance. The components dimension has NO file — it queries the existing component-registry/pattern-registry.
- Machine-checkable parts: ① existing search (exact id + shared-keyword matching over every registered entity → `similar_entities`), ②③⑤ difference claims must cite real evidence `{file, field, value}` (a claim without evidence — or citing a nonexistent file — fails closed: the AI must not invent differences to pass the gate), ⑨ duplication risk generated per registry entry. All-NONE differences with no similar entity is honestly UNCERTAIN_CONFIRM_REQUIRED (never a fabricated ALLOW).
- Decision output: `ALLOW_NEW | DENIED_REUSE_VARIANT | UNCERTAIN_CONFIRM_REQUIRED`; DENIED exits 1. Read-only — the gate never writes.

```text
python <component>/scripts/evaluate_new_entity.py --project-root . --proposal <proposal.json|yaml>
```

The six gates run as one pipeline (PRD §1.6 order, cheap first, first DENY terminates): ① MutationScope (F6 permit scope vs `--changes`) → ② Authority (PR-2 authority-map owner vs actor lane) → ③ ExistingTruth (F6 overall_verdict; SATISFIED+effective arms the NO-OP short-circuit) → ④ Conflict (cross-registry reference closure) → ⑤ NewEntity (this gate + the COMPONENT-GAP reference implementation wired in from `compile_frontend_component_gaps`, not rewritten) → ⑥ ArchCompliance (stack-baseline capability ownership scan). SATISFIED+effective with no conflict short-circuits: development allowed, document writes stay denied, gates 5/6 skipped (`short_circuited: true`). Every gate is opt-in: missing factsource → NOT_APPLICABLE; a project with none of the files gets `ok: true` with an explicitly empty judgment (`overall: null`) — zero behaviour change. Single gates can be probed with `--gate <name>`.

```text
python <component>/scripts/run_gate_pipeline.py --project-root . --task <task-id> [--changes <list.json> | --change <path>] [--authority-proposal <file> --actor-lane <lane>] [--proposal <file>] [--gate <name>]
```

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

Return a receipt with `changed`, `already_current`, `no_relevant_impact`, or `blocked`. `changed_outputs` lists only rewritten business delivery artifacts; generated lane/component receipt paths are reported separately as `metadata_outputs`. Before closing, check `session_gap_reminders` in the `pomaster.py` output: it fires (non-blocking) when `THREE-WAY-RECONCILIATION.yaml` is missing or older than the latest maintenance receipt, and the remedy is the gap-ledger three-piece set listed in `maintain` step 7. For PoMaster-orchestrated work, the sequence is:

```text
$pomaster maintain → trellis-update-spec → commit → trellis-finish-work
```

Direct Trellis work must invoke `$pomaster maintain` explicitly when frontend code or contracts may have changed. Do not modify, hook, wrap, or fork Trellis runtime.

The package-owned unified entrypoint is `python <pomaster>/scripts/pomaster.py --project-root . --task-id <task> --review-range <range> prepare|maintain|closeout|rebind|takeover|status|recover`. It is dry-run by default; `rebind`/`takeover` require explicit actor and reason. Takeover of an untrusted lineage starts a new trusted genesis (`previous_event_id: null`) instead of linking back to an unverified claimed tip. The single root `--confirm` creates a journaled all-or-nothing commit, and root aggregate current-state is committed last. Frontend implementation-origin P2 remains immutable across ordinary task-only provenance advances; it is not replaced merely because a maintenance task ID changes. A blocked summary begins with “本轮未完成” and keeps business scope, Frontend development, backend responsibility coverage, backend approval, integration, release, and documentation closeout separate.
