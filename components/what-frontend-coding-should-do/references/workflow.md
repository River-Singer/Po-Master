# Frontend v3 workflow

The component has two explicit, independently resumable modes. Persist state under the locked v3 output tree and recover from files, hashes, task IDs, and review ranges—not chat memory.

## `prepare`: BP blueprint → implementable frontend plan

1. **P0 Blueprint Valid** — accept only an approved/effective, version/hash-bound BP blueprint or an approved BP delta with its hash-bound acceptance receipt. Reject raw research, chat answers, repository inference, or a bare delta as product truth.
2. **Technical Audit** — evaluate business-to-frontend representation, state, permission, data, backend dependency, acceptance, risk, and non-functional feasibility. BP owns business meaning; Frontend derives technical and UI/UX plans. A technical conflict becomes a dependency-ordered BP feedback item, not a silent product rewrite.
3. **BP Feedback** — compile the full question list first. Ask the user whether to answer one stable-ID question at a time or provide one structured batch document. Bind any external register to the exact technical-assessment hash and generated immutable question set. Answers become product truth only after BP publishes a real authoritative delta; a terminal register must be accompanied by that delta and its separately generated acceptance receipt, which prepare revalidates and recomputes.
4. **Frontend Plan** — write only `outputs/frontend/10_planned/**`. Compile provider-neutral functional UI/UX, slices, acceptance plan, planned traceability, implementation mode, and selected frontend-hard-spec semantic IDs. An optional design provider may add evidence; its absence never removes the functional baseline.
5. **Parallel Backend Proposal** — maintain `outputs/handoffs/frontend-to-backend/source/**` and compile the machine contract plus `FRONTEND-TO-BACKEND.md`. This lane starts during preparation and continues during implementation.
6. **P1 Ready, then P2 Authorization** — preparation may pass P1 but never P2. The user selects `integrated` or `contract-first-parallel`; only `manage_frontend_lifecycle.py authorize --task-id <task>` may pass P2. It must match the selected native Trellis directory's `task.json.id`, re-verify every selected hard-spec semantic ID in both `implement.jsonl` and `check.jsonl`, and bind canonical installed filenames, bytes, and hashes to authorization. The parallel mode may start with a current backend proposal while integration/release remains blocked. Use native Trellis without modifying its runtime.

`prepare` may generate `.trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md`. It must not create or refresh final `.trellis/spec/guides/frontend/FRONTEND-ANATOMY.md` because no current implementation evidence exists yet.

## `maintain`: real implementation → current handoff

Run after the first implementation and after every later frontend task:

1. Bind the run to the current Trellis task, explicit diff/review range, BP hash, and repository revision.
2. Scan affected routes, pages, components, hooks, stores, API clients, schemas/types, tests, build/runtime commands, and acceptance paths into `outputs/frontend/20_verified/**`. Static observations are `discovered`, never automatically `verified`.
3. Reconcile the plan with code/API/test/runtime evidence. Promote only reviewable coordinates; mark missing, moved, conflicting, or no-longer-provable coordinates `stale` or `missing` and record drift.
4. Independently reconcile actual frontend API use against the backend handoff. Compile the handoff and emit a same-task/same-review-range receipt even when the decision is `no_relevant_impact`.
5. Compile the single, self-contained Chinese `.trellis/spec/guides/frontend/FRONTEND-ANATOMY.md` only from authoritative BP input plus planned and verified machine sources. Never read generated Markdown as a compiler source.
6. Persist the Anatomy receipt at `outputs/frontend/20_verified/lane-receipts/anatomy/<task>.yaml` and the backend receipt at `outputs/handoffs/frontend-to-backend/sync-receipts/<task>.yaml`. Pass those exact paths to `manage_frontend_lifecycle.py closeout`; the command reloads them, checks equality with the supplied objects, and recomputes the actual artifacts and source digests before returning the component receipt.

## Gates

| Gate | Meaning |
| --- | --- |
| P0 | BP baseline/delta valid |
| P1 | Frontend plan, feedback disposition, UI/UX functional spec, and acceptance plan ready |
| P2 | User authorization recorded; frontend-hard-spec selected; backend-related scope has at least a current proposal |
| P3 | Authorized frontend code complete and bound to the review range plus explicit test evidence (`not-applicable:<reason>` only when justified) |
| P4 | Persisted backend receipt, contract/Markdown, and source recompute to the same task/review scope; or an exact persisted no-impact receipt is current |
| P5 | Persisted Anatomy receipt, verified sidecars/snapshot, source digest, repository revision, and actual Anatomy bytes recompute to the same task/review scope |
| P6 | Backend baseline and integration/release evidence complete |
| P7 | P4, P5, and the maintenance receipt complete under one non-self-referential closeout basis digest; missing/stale artifacts block P4/P5/P7 |

P3, P5, and P6 are independent. In `contract-first-parallel` mode, P3 and P7 may pass while P6 remains blocked. Security, authorization, compliance, and ambiguous data-integrity blockers are never waived.

## PoMaster and native Trellis closeout

PoMaster-orchestrated work must run this component's `maintain` before native closeout:

```text
$pomaster maintain
→ trellis-update-spec
→ commit
→ trellis-finish-work
```

Direct native Trellis use must invoke `$pomaster maintain` explicitly when frontend code or contracts may have changed. Do not add Trellis hooks, wrappers, workflow edits, or runtime patches.

## Recovery and migration

On resume, validate digests and continue the incomplete mode. Invalidate only dependent nodes, preserve stable IDs and unaffected verified evidence, and never create parallel ledgers. v1/v2 tools exist for one migration cycle; new work always uses v3.
