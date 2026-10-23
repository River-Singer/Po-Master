# BP Machine Contract v1

This contract is the deterministic boundary between BP-owned working facts and downstream engineering. All `.yaml` files described here use JSON syntax so the toolchain remains standard-library only.

## Locked inputs

The compiler reads exactly these project-relative files:

```text
outputs/bp/00_input/source-register.yaml
outputs/bp/10_working/01_background-card.yaml
outputs/bp/10_working/02_claim-register.yaml
outputs/bp/10_working/03_business-semantic-model.yaml
outputs/bp/10_working/04_gap-conflict-register.yaml
outputs/bp/10_working/05_decision-register.yaml
outputs/bp/10_working/06_traceability-graph.yaml
outputs/bp/10_working/07_business-readiness.yaml
```

Every source has `schema_version: 1`, its locked `document_type`, and `authority: bp-owner`. Evidence uses stable IDs and fragment-level locators. Claims and every top-level semantic record carry all six status dimensions plus non-empty evidence references.

Trace nodes may resolve to evidence fragments, claims, semantic records, gaps, conflicts, or decisions. Relations use the shared contract vocabulary `supports`, `derived_from`, `constrains`, `precedes`, `governs`, `accepted_by`, `supersedes`, and `blocks`; compatible decision and analysis extensions are `conflicts_with`, `resolves`, `affects`, `depends_on`, and `verifies`.

## Published outputs

`compile_bp_blueprint.py` compiles both outputs as one atomic set:

```text
outputs/bp/30_publish/bp-blueprint.yaml
outputs/bp/30_publish/bp-approval-receipt.yaml
.trellis/spec/guides/product/BP-BLUEPRINT.md
```

The machine blueprint contains versioned metadata, a canonical payload hash, `artifact_state`, non-empty scope, inherited six-dimensional statuses, business-only semantics, provenance, gaps, conflicts, decisions, business readiness, and traceability. Markdown is a deterministic self-contained view and has no independent authority.

Business readiness is a derivation, not a claim: compile re-derives every scope from the gap-conflict-register (an unresolved blocking gap -> `blocked` with `blocker_ids`; only unresolved non-blocking gaps -> `conditional` with `advisory_ids`; none -> `ready`; resolved gaps never count; a gap blocks unless `blocking: false`). A scope declared `ready` while an unresolved blocking gap affects it, or any scope whose `{state, blocker_ids, advisory_ids}` differs from the derivation, fails compile with the fix command `derive_business_readiness.py --confirm` (which writes `07_business-readiness.yaml` with the same rule).

Run a dry-run by default, write only with `--confirm`, and verify freshness with `--check`:

```powershell
python <what-bp-should-do>/scripts/compile_bp_blueprint.py --project-root .
python <what-bp-should-do>/scripts/compile_bp_blueprint.py --project-root . --confirm
python <what-bp-should-do>/scripts/compile_bp_blueprint.py --project-root . --check
```

## Business-owned semantic collections

The only allowed `semantic_model` collections are:

```text
modules, actors, goals, triggers, contexts, objects, actions, preconditions,
rules, states, authorities, side_effects, failures, permissions, audits,
volumes, acceptances, processes, capability_scopes, platform_constraints,
work_environment_constraints, external_system_expectations
```

These records specify business meaning, outcomes, applicability, evidence, approval, and effectiveness. They do not select an enterprise Web representation.

## Forbidden downstream structures

Validation fails closed on structured page or route design, layout or information architecture, UI/request/edit/mode states, forms or accessibility, Frontend/Backend technical readiness, API endpoints or transport schemas, code/repository coordinates, and physical database tables or columns. Logical business objects, business states, business acceptances, and logical external-system expectations remain allowed.

## Six-dimensional status

Every claim and top-level semantic record carries:

```text
coverage_status, evidence_status, applicability, maturity,
approval_state, effective_state, evidence_refs
```

Allowed values follow `status-model.md`. `conditional` applicability requires its condition. Every evidence reference must resolve to the source register. Published `inherited_statuses` must exactly cover the top-level semantic IDs.

## Artifact lifecycle

The blueprint carries a document-level `artifact_state` that is independent of the per-claim six-dimensional status:

- `draft` — unconstrained working draft.
- `compiled` — a deterministic candidate has been produced from working sources. It may keep `approval_state=pending_review` and `effective_state=not_effective`, but it must NOT self-claim `approved` or `effective`.
- `published` — the artifact has been promoted to the current baseline by an external `bp-approval-receipt` and must have `approval_state=approved` and `effective_state=effective`.

`emit_bp_maintenance_receipt.py` maintains a `published` blueprint on the `bp-blueprint` chain (with a current approval receipt) and a `draft`/`compiled` candidate on its own `bp-blueprint-candidate` chain under `outputs/bp/20_candidate/` (no approval receipt; the published pair is never written). Promotion from `compiled` to `published` is recorded in `outputs/bp/30_publish/bp-approval-receipt.yaml` and verified downstream (PR4).

Promote with the compiler, never by hand-editing lifecycle fields:

```powershell
python <what-bp-should-do>/scripts/compile_bp_blueprint.py `
  --project-root . `
  --promote `
  --approval-receipt outputs/bp/30_publish/bp-approval-receipt.yaml `
  --confirm
```

`--promote` first verifies that the receipt currently approves the candidate compiled from the working sources (schema 2 semantic binding, blueprint id/version, scope coverage, effective at `--at`, default now). Only then does it set the background card's `artifact_state/approval_state/effective_state` to `published/approved/effective`, recompile, and write the background card, `bp-blueprint.yaml` and the canonical guide as one rollback-protected set. A receipt passed from another project path is also written to the canonical receipt path. Without `--confirm` it is a dry-run; a refused promotion writes nothing and returns the `emit_bp_approval_receipt.py` recovery command. Re-running it on an already published candidate is a no-op.

## Formal decision delta

A Frontend response or chat answer never becomes blueprint truth directly. BP publishes only a `schema_version: 2`, `document_type: blueprint-decision-delta`, `authority: bp-owner` document containing:

- delta ID and version;
- exact base blueprint version and canonical hash;
- owner, approval reference, timezone-aware approval time, and `approved` state;
- non-empty affected IDs that exist in the baseline;
- non-empty changes whose target IDs are affected and whose resolution references identify the feedback being formalized;
- explicit exceptions and supersedes arrays.

The validator writes only beneath `outputs/bp/30_publish/decision-deltas/`, and the filename must equal the delta ID:

```powershell
python <what-bp-should-do>/scripts/validate_bp_decision_delta.py `
  --project-root . `
  --baseline outputs/bp/30_publish/bp-blueprint.yaml `
  --delta inputs/approved-delta.json `
  --output outputs/bp/30_publish/decision-deltas/DELTA-ORDER-1.yaml `
  --confirm
```

This command publishes the approved BP delta only. Any consumer acceptance receipt belongs to the consuming Frontend or Backend workflow; BP does not create or claim ownership of that receipt.

## BP maintenance receipt

`emit_bp_maintenance_receipt.py` treats the singleton receipt as the latest compatibility view and plans one BP-owned write set:

```text
outputs/bp/30_publish/maintenance-events/<event-id>.yaml
outputs/bp/30_publish/maintenance-events/<event-id>.receipt.yaml
outputs/bp/30_publish/bp-maintenance-receipt.yaml
outputs/bp/30_publish/bp-blueprint.yaml
.trellis/spec/guides/product/BP-BLUEPRINT.md
```

The compiler candidate remains task-independent. The immutable component event records the stable `bp-blueprint` subject, predecessor, explicit task/review/actor/reason, layered authority/facts/artifact/provenance hashes, and before/after exact blueprint and guide bindings.

The facts layer is the semantic fingerprint (`fingerprint_versions.facts: 2`, profile `bp-blueprint/2`): it ignores document lifecycle (`blueprint.{sha256,artifact_state,approval_state,effective_state,issued_at}`) and working-source digests, which are provenance. The canonical payload hash `blueprint.sha256` still binds the guide's `Source-Digest` and every decision delta. Consequently:

- a promotion or re-issue that leaves business meaning untouched is a `provenance-advance`; when the trusted published pair on disk differs in bytes from the chain tip but carries the same authority and facts, the event records `boundary: {kind: provenance-rewrite, checked_against: previous-event-after}`;
- every event declares `fingerprint_versions`; a chain never falls back to an older version (`MAINTAIN_EVENT_COLLISION` / `FINGERPRINT_DOWNGRADE`);
- a tip written before this release (no `fingerprint_versions`, i.e. facts v1) is restated in v2 only when its v1 value still matches the trusted disk blueprint, recorded as `transition: {layer: facts, from: 1, to: 2, v1_anchor, v1_matched: true}`. A v1 mismatch is never laundered by the v2 profile and still fails with `MAINTAIN_EVIDENCE_DRIFT`. Its sibling `<event-id>.receipt.yaml` is the immutable typed aggregate component receipt for that event. The singleton receipt preserves its schema-version-1 aggregate fields as a latest compatibility view and adds references to both immutable files. Same-intent retries reuse both immutable payloads; either stable path containing different canonical bytes is a hard collision.

The default command is a no-write combined plan. `--confirm` applies the candidate blueprint, canonical guide, immutable event, and compatibility receipt as one rollback-protected set. Unchanged BP facts leave blueprint and guide bytes/mtime unchanged while a new task may append a provenance event. Changed working facts compile normal before/after artifacts and append an `evidence-advance` whose `advance` section (basis `deterministic-recompute`) cites the working sources and the approval receipt.

Before planning, the published pair on disk is judged against the chain tip:

| Disk vs tip | Disk vs compile of working sources | Class | Event |
|---|---|---|---|
| same facts, same bytes | — | legal, `exact` | `provenance-advance` or `evidence-advance` |
| same facts, other bytes | — | legal, `provenance-rewrite` / `renderer-upgrade` | `provenance-advance` (facts unchanged) |
| other facts | same facts | legal, `recompute-equal` (official `--confirm` / `--promote`) | `evidence-advance` |
| other facts | other facts | `TAMPER_SUSPECTED` | none; restore or recompile |

`renderer-upgrade` requires identical blueprint bytes and a tip whose guide hash equals the older renderer's output for the same document; the guide declares `<!-- Renderer: bp-guide/2 -->` (a guide without the line is `bp-guide/1`). An unknown renderer is untrusted and needs `--takeover`.

Events also record `working_sources` (path → sha256); a candidate event's `--changed-output` claims may only name working sources whose bytes differ from that record. An untrusted/manual current guide requires explicit `--takeover`; BP owner/subject/scope identity drift requires explicit `--rebind`. Both require an explicit actor and reason. The plan API `plan_bp_maintenance(...)` exposes all payloads and exact read-set hashes for the root PoMaster transaction.

It rejects Trellis-owned review paths other than the exact canonical BP guide and never creates a consumer acceptance receipt.

```powershell
python <what-bp-should-do>/scripts/emit_bp_maintenance_receipt.py `
  --project-root . `
  --task-id TASK-BP-ORDER-1 `
  --review-range BP-ORDER@1.0.0..delta-1 `
  --reviewed-at 2026-07-15T15:00:00+08:00 `
  --actor BP-OWNER-ORDER `
  --decision changed `
  --reviewed-path outputs/bp/10_working/05_decision-register.yaml `
  --affected-id RULE-ORDER-AUTHORITY `
  --changed-output outputs/bp/30_publish/bp-blueprint.yaml `
  --validation bp-machine-contract-valid `
  --evidence APPROVAL-ORDER-DELTA-1 `
  --reason "formal BP decision changed the business rule" `
  --confirm
```
