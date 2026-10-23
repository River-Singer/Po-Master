# Maintenance contract

Run maintenance from current Trellis task facts and an explicit diff/review range, not chat memory. Each component receipt records `schema_version`, `task_id`, `review_range`, an auditable timezone-aware `maintained_at` (BP retains the equivalent `reviewed_at`), `component_id`, `load_state`, nullable `decision`, `reviewed_paths`, `affected_stable_ids`, `changed_outputs`, `validations`, `evidence`, `reason`, and `blockers`. It may additionally carry a nullable `effective_code` block with the shape `{ statements: <int or "no-runtime-data">, source: <coverage-summary-path or null>, tool: <c8|istanbul|pytest-cov|jacoco|none> }`. `effective_code.statements` is taken from the coverage tool's own statements count (c8/istanbul for JS/TS, pytest-cov for Python, JaCoCo for Java) with declaration-class files excluded per `components/what-tester-should-do/skills/quality-architecture-gate/references/coverage-policy.md §3`; when a maintenance run has no coverage summary available, record `no-runtime-data` rather than estimating. Older receipts without an `effective_code` field remain valid and are treated as `effective_code: null`.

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
Planned claims never pass as verified facts. A change of the verified backend
facts is admitted only as `evidence-advance` with an explicit actor and reason
and an ADVANCE section (changed evidence references, old/new anchors, affected
claim IDs, B0–B7 re-judgement); otherwise it is `ADVANCE_EVIDENCE_REQUIRED`.
An Anatomy that a separately run compiler produced deterministically from the
current sources is `recompute-equal`; a hand-edited Anatomy or receipt stays
`MAINTAIN_CONTENT_CONFLICT`.

The backend receiver is loaded independently when the task includes accountable review of an exact frontend proposal. Its receipt uses the normal component maintenance decisions, while its domain outcome remains separately one of intake, in-review, needs-change, rejected, confirmed, baseline, or changed. It writes only `outputs/handoffs/backend-to-frontend/**`, revalidates proposal ID/version/semantic hash/exact artifact hash/candidate hash, and never emits implementation, database, scan, runtime, or Backend Anatomy claims. When receiver evidence is relevant to backend lifecycle closeout, it is referenced as a lane receipt inside the single lifecycle component receipt; do not submit two receipts for the same component ID. Receiver approval follows the semantic `proposal_binding` (ID/version/semantic hash); a task-rollover recompile that only changes the proposal bytes keeps the approval and is reported as `proposal_artifact_changed`. When an official receiver recompile rewrites a receipt that immutable backend history bound, the next backend event records it as a `receipt_superseded` retirement (`last_anchor{path, sha256}`, `replacement_id: path#sha256=<new>`) only if the new receipt's `compiled_hashes` bind the current response and Markdown; any other receipt drift stays `MAINTAIN_EVIDENCE_DRIFT`.

Frontend `maintain` starts from the current task and explicit diff/review range. It reconciles affected sources under `outputs/frontend/20_verified/**`, the frontend-to-backend handoff lane, and `.trellis/spec/guides/frontend/FRONTEND-ANATOMY.md`. The Anatomy lane and backend-handoff lane each return a receipt bound to the same `task_id` and `review_range`; missing, stale, mismatched, or blocked lane evidence blocks P7 closeout. Static code discovery alone is not verification. The frontend maintenance receipt MUST populate `effective_code` with the coverage-summary-derived statements total or `"no-runtime-data"` when no coverage summary is available.

Root Frontend maintenance executes the real component pipeline in one overlay:
repository scan, explicit evidence reconciliation, production UI-content truth,
lifecycle reconciliation, frontend-to-backend handoff compilation, and Anatomy
compilation. Changed source facts require `--frontend-verification-evidence`;
content evidence or route overrides use `--frontend-content-evidence` and
`--frontend-route-entry`. An unchanged complete scan may reuse the previously
verified evidence while advancing task/review provenance; that reuse is per item
and only while the adjudicated wording is unchanged, because a content item's
stable ID is copy-insensitive by design. Root never fabricates
sidecars, lane receipts, or Anatomy hashes.

The frontend admission is two-staged. ① Boundary: the 00–07 projection on
disk, in the fingerprint versions the previous event declared, must equal its
after-state (`exact` / `provenance-rewrite`); otherwise the change is
`BOUNDARY_UNEXPLAINED` unless `--frontend-verification-evidence` is supplied,
in which case the planned recompute must equal the disk (`recompute-equal`) or
it is `TAMPER_SUSPECTED`. Deterministic artifacts whose bytes match neither the
previous event nor the plan are `MAINTAIN_CONTENT_CONFLICT`. ② Event-internal:
planned facts equal to the anchor are a `provenance-advance`; a facts change is
an `evidence-advance` only with evidence, explicit actor and reason, and a PASS
of the fixed minimal re-judgement (explicit evidence, retirements, content
truth, snapshot digest); a healthy-chain takeover never advances facts. With
evidence, the lifecycle reconciliation runs in `evidence-advance` mode (task
rollover and verified state allowed, no expiry check, evidence modules still
inside the authorized scope).

The verification snapshot is not covered by the sidecar `source_digest`, so its
derived values are recomputed rather than trusted: `counts` from the 01–04
collections, `verified_module_ids` / `module_results` from the verified
modules and records, and the identity keys against every sidecar. Scan,
reconcile (for the discovered input), the delivery validator and root
maintenance share one derivation; a difference is `MAINTAIN_EVIDENCE_DRIFT`
with `reason_code: TAMPER_SUSPECTED` and
`conflict_object: …/00_verification-snapshot.yaml#<field>`.

P3 frontend code completion, P6 integration/release readiness, and P5 Anatomy currency are independent. In `contract-first-parallel` mode, P3 and P7 may pass while P6 remains blocked by an unconfirmed backend baseline or missing integration evidence. Every frontend code completion still synchronizes the backend handoff or records `no_relevant_impact`. Legacy v1/v2 content is reviewed only for an explicit migration.

For the BP component, maintenance reviews only affected business working sources and incoming directional feedback. Recompile the canonical business payload and `.trellis/spec/guides/product/BP-BLUEPRINT.md` when business facts changed; otherwise run the compiler freshness check. Preserve the BP payload hash for delta binding. The receipt emitter itself writes neither Trellis nor a consumer acceptance receipt; only the BP compiler owns the exact canonical guide write.

The BP admission judges the trusted published pair on disk against the chain tip in three classes. Equal facts (`bp-blueprint/2` semantic fingerprint) are legal: `exact`, `provenance-rewrite` (promotion, re-issue date, working-source digests), or `renderer-upgrade` (same blueprint bytes; the tip recorded an older renderer's output of the same document; guides declare `<!-- Renderer: bp-guide/N -->`, and `bp-guide/1` is the legacy guide without that line). Different facts that equal the deterministic compile of the current working sources — an official `compile_bp_blueprint.py --confirm` or `--promote` — are legal (`recompute-equal`). Anything else is `TAMPER_SUSPECTED` with `git checkout` and recompile recovery commands. A facts change against the tip is an `evidence-advance` with basis `deterministic-recompute`: it needs an explicit actor and reason (root maintain passes `actor_explicit`/`reason_explicit`; otherwise `ADVANCE_EVIDENCE_REQUIRED`) and its ADVANCE evidence is the working sources plus the current approval receipt bound to the new semantics. A `draft`/`compiled` candidate is maintained on its own chain (`subject_id: bp-blueprint-candidate`, `outputs/bp/20_candidate/maintenance-events/**`, compatibility receipt `outputs/bp/20_candidate/bp-candidate-maintenance-receipt.yaml`): it needs no approval receipt, never writes the published pair, and records `working_sources` so later events can prove which sources changed. When the published chain opens from a promoted candidate whose tip carries the same facts, its genesis is `initial-publish` with `candidate_event_id`.

PoMaster maintenance covers non-spec BP, anatomy, handoff, and navigation artifacts. `.trellis/spec/{frontend,backend}/` are writable project spec directories: the hard-spec providers seed only missing universal protocol files there (an optional, non-locking, non-destructive seed that never overwrites an existing protocol), while native `trellis-update-spec` maintains the project's spec by editing those numbered protocol files in place rather than creating parallel project files and stable project knowledge in `.trellis/spec/guides/**` where no component owns an exact generated guide file. The living manuals under `.trellis/spec/guides/{product,frontend,backend}/` are compiled by their component owner via the maintenance-contract's per-component receipt path; native `trellis-update-spec` still owns the thinking guides at `.trellis/spec/guides/*.md`, `.trellis/spec/guides/GUIDES-GOVERNANCE.md`, `.trellis/spec/guides/pomaster/**`, and `.trellis/spec/pomaster/**`. Closeout order remains `pomaster maintain -> trellis-update-spec -> commit -> trellis-finish-work`; PoMaster never hooks or edits Trellis runtime.

## Stable subjects and immutable maintenance events

A living manual has a stable `subject_id`. A Trellis `task_id` and
`review_range` identify one maintenance event; they never become the permanent
identity or authority of the manual. Every loaded living-manual component
appends an immutable event and typed event receipt in its owned output root.
Existing task receipts and the singleton BP receipt remain compatibility views,
not historical authority.

Every event separates `authority_sha256`, `facts_sha256`,
`artifact_sha256`, and `provenance_sha256`. A new task may append a
`provenance-advance` when authority, verified facts, and deterministic
artifacts are unchanged. Verified facts that legitimately change inside the
event are admitted only as `evidence-advance` (explicit evidence, explicit
actor/reason, passing content re-judgement; see "Legal advance" below); a BP
first publish without any prior artifact, a BP candidate chain genesis, and a BP
published chain opened from its promoted candidate are `initial-publish`. Legacy
component types are read through aliases (`backend-<command>:` prefix removed;
`facts-change` / `facts-changed` → `evidence-advance`), and new events always
write the formal class. Authority or scope changes require an explicit,
dry-run-first `rebind`; missing or untrusted legacy lineage requires explicit
`takeover`. A takeover starts a new trusted genesis (`previous_event_id: null`)
and never links the replacement chain back to an unverified claimed tip.
`legacy-baseline-observed` applies only when the component's event directory is
empty: a current-state projection (or the singleton BP receipt) that is missing
or points at `null` while immutable `ME-*.yaml` events exist is
`MAINTAIN_TAKEOVER_REQUIRED` with `reason_code: ORPHAN_EVENTS`, and the takeover
event records the history it orphaned in `orphaned_event_ids`. This holds for
the Frontend, Backend, BP, and root aggregate chains alike.
Evidence drift, edited generated artifacts, immutable event
collisions, and plan/confirm CAS drift remain fail closed.

Root `maintain` classifies relevant components before any domain admission. It
aggregates exactly one same-task/same-review receipt per fixed slot, rejects
output-owner conflicts, then commits component events, compatibility views,
the root envelope, component states, and
`outputs/audit/maintenance-current-state.yaml` in one transaction. The
aggregate helper is a validator and always reports `committed: false`; only the
root transaction result may report a commit.

Every current-state pointer is verified through the complete predecessor chain,
not only the tip. Component chains also verify each canonical typed immutable
receipt. Every source read and target before-hash is retained through confirm;
target overlap reports `MAINTAIN_CONTENT_CONFLICT`, while non-target evidence
drift reports `MAINTAIN_EVIDENCE_DRIFT`. Frontend state, Backend state, then the
aggregate root state are terminal writes, with the aggregate state always last.

Stable failures are `MAINTAIN_REBIND_REQUIRED`,
`MAINTAIN_TAKEOVER_REQUIRED`, `MAINTAIN_CONTENT_CONFLICT`,
`MAINTAIN_EVIDENCE_DRIFT`, and `MAINTAIN_EVENT_COLLISION`. Their envelope
includes the hash type, conflict object, expected/actual digests, retryability,
and recovery action.

## Legal advance (拦内容不拦哈希)

Hash equality is a transport check, not a content verdict. The normative
contract is `.trellis/spec/pomaster/legal-advance-contract.md`; the single
implementation is `scripts/legal_advance.py` (pure, stdlib-only), and
`pomaster_transaction.classify_maintenance_admission` only delegates to it.

- Every change is classified as `TAMPER`, `LEGAL_CHANGE`
  (basis `explicit-evidence` or `deterministic-recompute`), or `UNDECIDABLE`
  (fail closed, with `reason_code`, bounded `details`, and copy-pasteable
  `recovery_commands`).
- A legitimate facts change is admitted as `evidence-advance` only with an
  immutable `advance` section (`pomaster-advance/v1`): explicit actor and
  reason, evidence references and digest, old/new anchors, affected stable IDs,
  and a passing content re-judgement. Provenance-only changes stay
  `provenance-advance`.
- Semantic fingerprints strip provenance *by path* through versioned profiles
  (`frontend-facts`, `frontend-artifact`, `bp-blueprint`, …). A chain records
  `fingerprint_versions`, never falls back to an older version, and a v1
  mismatch is never laundered by a v2 recompute.
- Retiring a record (`missing_retired`, `receipt_superseded`,
  `provider_not_applicable`, `delta_absorbed`, `opt_in_retired`) is an explicit,
  attributable ledger entry, not a permanent drift.
- The error envelope adds `reason_code`, `details`, and `recovery_commands`
  only when present; legacy consumers keep the exact previous shape.

## ADVANCE re-judgement (ADVANCE 复判)

An `evidence-advance` re-runs content gates over its delta before the event is
written (`rejudge.selection.rules_version: rejudge-rules-v1`). Frontend: the
lane invariants (explicit evidence, retirements, content truth, snapshot
digest) always run; the content gates are selected from the registry by the
changed paths (overlay targets whose bytes differ, plus the source file of
every verified record that appeared, disappeared, moved, changed its bound
hash or evidence state) and by the affected IDs, cheapest first and without
short-circuiting. Scanner findings in untouched files are `inherited`, not
blocking. Frontend events record the adopted `opt_in_layers`; a layer adopted
at the anchor and absent now needs an `opt_in_retired` retirement
(`last_anchor{layer, path}`, accepted by reconcile only when the artifact is
gone). BP: `bp.compile.validate`, `bp.readiness.derived` and (published lane)
`bp.approval-receipt.current`. Any non-PASS verdict writes nothing and fails
with `MAINTAIN_EVIDENCE_DRIFT` / `reason_code: ADVANCE_REJUDGE_FAILED`,
`conflict_object` = the first failing gate, `details{verdict, violations[],
gates_run}` and the rerun command; a dry-run shows the persisted shape as
`admission.rejudge_preview`.

## Content gate registry (内容闸注册表)

Every content gate is registered once (`scripts/content_rejudge.py` engine;
frontend table `frontend_gate_registry.FRONTEND_GATES`): stable gate id
(`fe.cc.*` the 23 validator cross-checks, `fe.lc.*` lifecycle-only P2 gates,
`fe.rgp.*` the six-gate pipeline, `fe.scan.*` scanners), trigger path globs,
cost, kind (`doc`: every finding blocks; `scan`: during an ADVANCE
re-judgement only findings inside changed files — or not attributable to a
file — block, the rest are counted as `inherited`), phases (`authorize`,
`code-check`, `maintain`; measurement gates such as performance/a11y are not
`authorize` gates), and the opt-in layer probe. The delivery validator runs the
`code-check` set through the registry and derives its opt-in visibility from it,
so "adopted means enforced" is kept in one table. Selection maps changed paths
and affected IDs to gates, cheapest first; an unmatched planning document
selects the whole `authorize` set; an opt-in layer that existed at the anchor
and disappeared without an `opt_in_retired` entry is a DENY.

Backend content gates (`evaluate_backend_gates.BACKEND_REJUDGE_GATES`, kind `scan`):
`be.b3.conclusions` (architecture-map conclusions are exactly `matched` or
`drifted`), `be.b4.api-coordinates` (each API-map controller coordinate is a
project-relative file that exists and contains the route literal; every
operation of `06-api-contract-plan.md` has a row), `be.b5.migrations` (cited
migration files exist), `be.b6.test-evidence` (cited test files exist and
contain the cited case). Findings are attributed to the map that makes the
claim. The same scans are B3-B6 blockers at closeout; a backend
`evidence-advance` runs the gates selected by its changed fact paths and is
denied (`ADVANCE_REJUDGE_FAILED`, `details.denied_gates` / `details.findings`)
only by findings in maps it changed.

BP↔backend B0 (coarse mode, `evaluate_backend_gates.bp_binding`): the SHA declared in
`outputs/backend/00_input/bp-baseline-reference.md` is compared with the published
`bp-blueprint.yaml`. Equal -> `CURRENT`. Otherwise the BP publish event chain
(`bp-maintenance-receipt.yaml` latest event -> `previous_event_id`, each
`after.guide_source_sha256`) must contain it, else `UNDECIDABLE` (blocked: re-pin
after a per-ID review). Consumed BP IDs are the optional `- 消费 BP ID：` line plus
every BP ID found in `outputs/backend/10_planned/*.md`; without a BP semantic index
every consumed ID counts as affected: none -> `UNAFFECTED` (B0 passes with a
`provenance-advance` advisory and the backend event records `bp_binding`), some
-> `AFFECTED` (B0 blocked, `bp_binding.affected_ids`). A repository without a
published BP keeps the 64-hex rule (`UNVERIFIABLE` advisory).

Receipts are re-checked by value (`fe.cc.receipt_digests`, code-check/maintain):
every frontend maintenance receipt's bound lane receipts must exist, and the
receipt the lifecycle currently stands on (anatomy track `current`, same lane
digest and review range) is recomputed in full - `source_digest` over the
lifecycle verification reconciliation and both lane receipts, plus each lane
digest - with the same `delivery_truth_contract.maintenance_receipt_digests`
that closeout uses. Existing-truth `--check` re-reads machine evidence by value.
