# Maintenance contract

Run maintenance from current Trellis task facts and an explicit diff/review range, not chat memory. Each component receipt records `schema_version`, `task_id`, `review_range`, `component_id`, `load_state`, nullable `decision`, `reviewed_paths`, `affected_stable_ids`, `changed_outputs`, `validations`, `evidence`, `reason`, and `blockers`. It may additionally carry a nullable `effective_code` block with the shape `{ statements: <int or "no-runtime-data">, source: <coverage-summary-path or null>, tool: <c8|istanbul|pytest-cov|jacoco|none> }`. `effective_code.statements` is taken from the coverage tool's own statements count (c8/istanbul for JS/TS, pytest-cov for Python, JaCoCo for Java) with declaration-class files excluded per `components/what-tester-should-do/skills/quality-architecture-gate/references/coverage-policy.md §3`; when a maintenance run has no coverage summary available, record `no-runtime-data` rather than estimating. Older receipts without an `effective_code` field remain valid and are treated as `effective_code: null`.

Only a loaded component has a decision. Preserve unchanged human-confirmed content and stable IDs. Update existing authoritative artifacts in place; do not create parallel BP, anatomy, API, or issue ledgers.

For `load_state: loaded`, `decision` is one of `changed`, `already_current`, `no_relevant_impact`, or `blocked`. A non-loaded component uses `decision: null`; `placeholder` is retained only for older structure receipts and is not a successful domain check. A changed receipt lists only outputs actually rewritten. `already_current` means relevant artifacts were checked and already match evidence. `no_relevant_impact` means the reviewed scope cannot affect that component's owned artifacts.

An aggregate must list all five slots in manifest order, reject missing/duplicate/unknown receipts and output-owner conflicts, and remain blocked if any loaded component is blocked. Identical task/diff and document state must produce no content change.

For the frontend component, `prepare` and `maintain` are separate resumable modes. `prepare` reconciles the BP-bound planned sources under `outputs/frontend/10_planned/**`, the implementation brief, BP feedback, and the parallel backend proposal. It must not create a final Anatomy when no verified implementation exists.

For ordinary backend work, `backend-hard-spec` records the governance result
for the managed baseline and `what-backend-coding-should-do` emits one
aggregate-compatible maintenance receipt under
`outputs/backend/20_verified/receipts/<task>.maintenance.yaml`. `prepare`
reconciles input/planned sources and the Backend Implementation Brief;
`maintain` promotes complete verified sources only with repository,
migration/schema, API, test, and runtime evidence plus a matching verified
receipt; `closeout` rechecks both backend guides and current evidence bytes.
Planned claims never pass as verified facts.

The backend receiver is loaded independently when the task includes accountable review of an exact frontend proposal. Its receipt uses the normal component maintenance decisions, while its domain outcome remains separately one of intake, in-review, needs-change, rejected, confirmed, baseline, or changed. It writes only `outputs/handoffs/backend-to-frontend/**`, revalidates proposal ID/version/semantic hash/exact artifact hash/candidate hash, and never emits implementation, database, scan, runtime, or Backend Anatomy claims. When receiver evidence is relevant to backend lifecycle closeout, it is referenced as a lane receipt inside the single lifecycle component receipt; do not submit two receipts for the same component ID.

Frontend `maintain` starts from the current task and explicit diff/review range. It reconciles affected sources under `outputs/frontend/20_verified/**`, the frontend-to-backend handoff lane, and `.trellis/spec/guides/frontend/FRONTEND-ANATOMY.md`. The Anatomy lane and backend-handoff lane each return a receipt bound to the same `task_id` and `review_range`; missing, stale, mismatched, or blocked lane evidence blocks P7 closeout. Static code discovery alone is not verification. The frontend maintenance receipt MUST populate `effective_code` with the coverage-summary-derived statements total or `"no-runtime-data"` when no coverage summary is available.

P3 frontend code completion, P6 integration/release readiness, and P5 Anatomy currency are independent. In `contract-first-parallel` mode, P3 and P7 may pass while P6 remains blocked by an unconfirmed backend baseline or missing integration evidence. Every frontend code completion still synchronizes the backend handoff or records `no_relevant_impact`. Legacy v1/v2 content is reviewed only for an explicit migration.

For the BP component, maintenance reviews only affected business working sources and incoming directional feedback. Recompile the canonical business payload and `.trellis/spec/guides/product/BP-BLUEPRINT.md` when business facts changed; otherwise run the compiler freshness check. Preserve the BP payload hash for delta binding, and emit the BP maintenance receipt without writing Trellis or a consumer acceptance receipt.

PoMaster maintenance covers non-spec BP, anatomy, handoff, and navigation artifacts. Governance sync exclusively manages code-spec baselines under `.trellis/spec/{frontend,backend}/`; native `trellis-update-spec` maintains stable project knowledge in `.trellis/spec/guides/**` where no component owns an exact generated guide file. The living manuals under `.trellis/spec/guides/{product,frontend,backend}/` are compiled by their component owner via the maintenance-contract's per-component receipt path; native `trellis-update-spec` still owns the thinking guides at `.trellis/spec/guides/*.md`, `.trellis/spec/guides/GUIDES-GOVERNANCE.md`, `.trellis/spec/guides/pomaster/**`, and `.trellis/spec/pomaster/**`. Closeout order remains `pomaster maintain -> trellis-update-spec -> commit -> trellis-finish-work`; PoMaster never hooks or edits Trellis runtime.
