# Frontend v3 maintenance and validation

## Scope the review

Start from the current Trellis task and an explicit diff/review range. Map affected code to BP IDs, modules, pages/scenes, state ownership, backend operations, schemas, tests, runtime paths, planned traceability, and prior verified coordinates. Re-check the dependency closure; preserve unrelated stable IDs and verified evidence.

Repository behavior is current implementation evidence, never BP product truth. A changed API use cannot silently promote a backend proposal. Expired exceptions, mismatched hashes, moved symbols, failed tests, and runtime drift remain explicit blockers or stale facts.

UI content maintenance uses one schema and one selected extractor profile. React JSX/TSX and Vue 3 SFC route closures are supported with package-pinned tree-sitter adapters. Vue template/script syntax, interpolations and directives, local component imports, custom-component/slot projection, parser versions, and external or dynamic render boundaries are validated fail-closed. A closure containing both React and Vue render files is blocked explicitly until the contract can represent multiple profiles.

## Required lane sequence

1. Scan code into discovered candidates.
2. Reconcile code, frontend-contract/API, test, and runtime evidence into `20_verified`.
3. Reconcile actual frontend API use into the backend source sidecars and compile its contract/Markdown.
4. Compile `FRONTEND-ANATOMY.md` only when the v3 verified bundle is complete and same-scope.
5. Emit producer-typed v3 Anatomy and backend-handoff lane receipts with identical blueprint hash, `task_id`, and `review_range`; bind their state to artifact/source digests, evidence, and required validations. Persist them only at `outputs/frontend/20_verified/lane-receipts/anatomy/<task>.yaml` and `outputs/handoffs/frontend-to-backend/sync-receipts/<task>.yaml`.
6. Run lifecycle `closeout` with both exact persisted paths. Normal work must match `implementation_authorization.task_id`; adoption must match its independently persisted `verification_reconciliation.task_id`. Closeout reloads each receipt and requires byte-parsed content equal to the supplied object.
7. Recompute trust from producer sources: Anatomy must match the current six verified sidecars, snapshot task/review/BP/repository revision, source digest, and actual `.trellis/spec/guides/frontend/FRONTEND-ANATOMY.md` SHA/bytes. Backend must match current source digest, deterministic contract and Markdown bytes/hashes, and the persisted receipt; no-impact must also be an exact persisted producer receipt with no stale contract/Markdown.
8. Block P4, P5, and P7 when either receipt or its actual source/artifact is missing, stale, edited, scope-mismatched, structurally incomplete, or digest-unbound. P7 records `closeout_basis_sha256`, calculated only from completed lifecycle/reconciliation/lane inputs.

All writers must be dry-run by default where they expose mutation, stage and validate before replacement, preserve the last valid output on failure, and avoid rewriting identical bytes/mtime.

## Receipt

The component receipt contains `task_id`, `review_range`, `component_id`, `load_state`, `decision`, `reviewed_paths`, `affected_stable_ids`, `changed_outputs`, `metadata_outputs`, `validations`, `evidence`, `closeout_basis_sha256`, `effective_code`, `reason`, and `blockers`.

- `changed`: at least one listed owned output was actually rewritten.
- `already_current`: relevant outputs were checked and already matched.
- `no_relevant_impact`: the task/diff cannot affect the owned artifacts.
- `blocked`: reconciliation or safe generation could not complete; list actionable blockers.

`effective_code` mirrors `pomaster/references/maintenance-contract.md` L3: shape `{ statements, source, tool }`. `statements` is the coverage tool's own statements total (declaration-class files excluded per `quality-architecture-gate/references/coverage-policy.md §3`) or the string `"no-runtime-data"` when no coverage summary is available for this maintenance run. The frontend maintenance receipt MUST carry this field; older receipts without it remain backward-compatible when parsed as `effective_code: null`.

Receipt paths under `sync-receipts`, `lane-receipts`, and `receipts` are metadata outputs. They do not by themselves promote a lane or component decision to `changed`.

Do not claim `changed` for planned writes, dry-run plans, or unchanged outputs. Every frontend code completion must return a backend-handoff decision, including no impact.

## Cross-task lineage

`frontend-delivery-current-state` is the stable subject. The implementation
authorization task remains the immutable implementation origin; a later
maintenance task does not need a replacement P2 receipt merely to refresh
provenance. Verified sidecars use an explicit semantic projection that excludes
only task/review/repository/time/trigger provenance. Raw sidecar bytes, snapshot
source digest, referenced file SHA values, generated body bytes, and handoff
artifacts are still validated and protected by the transaction read set.

An unchanged task transition appends a `provenance-advance` and preserves its
predecessor. Authority or scope changes require `rebind`. A stale file SHA,
sidecar source digest, content-truth blocker, edited generated manual, stale lane
receipt, or CAS drift is not provenance and remains fail closed. Existing
`receipts/<task>.maintenance.yaml` files are compatibility views; immutable
events and typed event receipts live under `20_verified/maintenance-events/`.

### Facts fingerprint v2

New events declare `fingerprint_versions` (`authority: 1, facts: 2,
artifact: 1`; a missing field means all `1`). Facts v2 applies the
`frontend-facts` profile of `scripts/legal_advance.py` to the 00–07 field
projection: `repository_revision`, `verified_at`, `task_id`, `review_range`,
`maintained_at`, and `reconciled_at` are stripped by path at any depth, so a
HEAD-only commit between two maintains is a `provenance-advance`. The live bytes
of source files named by lifecycle evidence are no longer part of the facts
digest; they stay in the event evidence and the transaction read set.

When the previous event still declares facts v1, maintain recomputes the disk
projection with v1. Only if it equals the previous after-state is the anchor
restated in v2, and the event records `transition: {layer: facts, from: 1,
to: 2, v1_anchor, v1_matched: true}`. A v1 mismatch keeps the strict comparison
and fails closed (`MAINTAIN_EVIDENCE_DRIFT`); it is never laundered by a v2
recompute. Versions never fall back (`MAINTAIN_EVENT_COLLISION` /
`FINGERPRINT_DOWNGRADE`).

### P2 authorization vs progress

The P2 receipt (`schema_version: 4`) binds the predevelopment confirmation's
authorization fingerprint and the responsibility matrix semantics. Slice status,
readiness dimensions, and raw confirmation/Markdown/matrix bytes are advisory
only. Root maintain and the write hook read the same verdict, so a slice marked
implemented during maintenance no longer turns P2 stale.

## New-developer audit

Sample a critical journey from BP meaning through operation steps, pages/states, permissions, backend capability, exact code symbols, API use, tests, runtime acceptance, reverse impact, and known drift. A developer receiving only `FRONTEND-ANATOMY.md` plus the repository must be able to operate, locate, modify, and verify the current frontend without reading frontend-hard-spec正文.
