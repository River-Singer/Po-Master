---
name: what-backend-coding-should-do
description: Prepare, maintain, and close out evidence-backed backend implementation guides, or independently receive and review an exact frontend contract proposal through the preserved backend-owned receiver.
---

# Backend Lifecycle and Contract Receiver

This component has two explicit, isolated modes. Return `load_state: loaded`
for either mode, but never let receiver-only review initialize lifecycle
outputs or let lifecycle initialization write receiver artifacts.

## Receiver-only mode

Use this mode when an accountable Backend/API/Architecture owner is receiving
a compiled `frontend-backend-contract`.

Read [backend-response-contract.md](references/backend-response-contract.md),
then use `scripts/manage_backend_contract_response.py` in two dry-run-first
steps:

1. `prepare` pins the exact proposal contract ID, version, semantic hash,
   persisted artifact SHA-256, candidate OpenAPI SHA-256, reviewed scope,
   accountable owner, evidence, and requested outcome into backend-owned
   source.
2. `compile` re-reads the current proposal bytes, rejects stale or mismatched
   bindings, and deterministically emits the machine response, Chinese review
   view, and task-bound component receipt.

Supported workflow states are `intake` and `review`. Supported response
outcomes are `needs-change`, `rejected`, `confirmed`, `baseline`, and
`changed`; `intake` and `in-review` are non-authoritative intermediate
outcomes. `baseline` requires a versioned authoritative API reference and
hash. `changed` requires prior version, impact, compatibility, migration
coordination, and rollback evidence. These records may reference an
architecture decision, but architecture acceptance never baselines API fields.

Write only `outputs/handoffs/backend-to-frontend/**`. Never mutate
`outputs/handoffs/frontend-to-backend/**`, `outputs/bp/**`, `.trellis/spec/**`,
frontend sources, or Trellis task files.

Receiver-only delivery does not produce backend implementation plans,
database or schema migrations, repository scans, runtime evidence,
maintenance/anatomy output, `outputs/BACKEND-ANATOMY.md`, or
`outputs/backend-anatomy/**`.

## Backend lifecycle mode

Use lifecycle mode for ordinary backend development and maintenance. Read:

- [workflow.md](references/workflow.md)
- [output-path-policy.md](references/output-path-policy.md)
- [evidence-model.md](references/evidence-model.md)
- [backend-guide-contract.md](references/backend-guide-contract.md)

The authority chain is BP baseline/delta → `.trellis/spec/backend/**`
backend code-spec baseline → `outputs/backend/**` implementation
sources/evidence → `.trellis/spec/guides/**` project guides and deterministic
living manuals.

Run `prepare` before implementation:

1. Initialize or validate only `outputs/backend/**`,
   `outputs/handoffs/backend-to-bp/**`, and
   `outputs/handoffs/backend-to-test/**`.
2. Complete BP references and the full `10_planned/**` set.
3. Compile
   `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md` from
   `00_input/** + 10_planned/**` only.

After `prepare` and real implementation, optionally run
`scripts/compile_backend_verified_artifacts.py --project-root .` as a dry-run
preview to scaffold `20_verified/**` from `10_planned/**` and `00_input/**`. It
fills cross-references and tables but keeps every document `unverified`; use
`--confirm` only when you want to refresh placeholder files. It never
overwrites files that already contain non-placeholder substantive content and
never asserts `verified` on your behalf.

Run `maintain` after implementation:

1. Promote the complete fixed `20_verified/**` source set only after every
   document has real evidence and no placeholder.
2. Bind each verified maintenance event strictly to its Trellis task, review
   range, repository revision, and BP baseline. A later task may advance the
   same stable backend subject when authority, facts, and generated artifacts
   are unchanged; it appends an immutable event instead of rewriting history.
   The verification snapshot must also record a timezone-aware ISO-8601
   `验证时间`; it is event provenance and is excluded from long-lived facts and
   Anatomy content hashes.
3. Bind five different original files with
   `evidence_path[repository-code]`,
   `evidence_path[migration-schema]`, `evidence_path[api-contract]`,
   `evidence_path[tests]`, and `evidence_path[runtime-deployment]`.
4. Compile `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`.

The latest component receipt remains the fixed-slot aggregate compatibility
view. Immutable events live under
`outputs/backend/20_verified/receipts/events/<event-id>.yaml`; their typed
immutable receipts live under
`outputs/backend/20_verified/maintenance-events/<event-id>.receipt.yaml`.
Authority or scope changes require explicit `rebind`; legacy
or otherwise untrusted state requires explicit `takeover`. Evidence drift,
generated-content drift, event collisions, and read-set/target CAS conflicts
remain fail-closed and cannot be waived by either action.

Run `closeout` by checking both guides byte-for-byte, revalidating evidence
digests and scope, and returning `changed`, `already_current`,
`no_relevant_impact`, or `blocked`.

Before returning the `closeout` receipt, backend maintain MUST run
`audit-spec-intrusion` as a spec-hygiene checkpoint:

```text
python <pomaster>/scripts/audit_spec_intrusion.py --project-root . --component-owner what-backend
```

Exit codes: `0` proceeds; `1` warnings must be acknowledged by main agent
before closeout resumes; `2` hard-fail BLOCKS closeout until the offending
content is removed from `.trellis/spec/backend/**` or
`.trellis/spec/guides/backend/**` (see GUIDES-GOVERNANCE.md §3). The current
Backend Anatomy compiler is active; this audit protects both the universal
`spec/backend` baseline and the compiler-owned Backend guides from accidental
edits or evidence intrusion.

Lifecycle commands are dry-run by default. Only explicit `--confirm` may
create templates or replace a canonical guide. Initializer excludes both
guides and the entire `outputs/handoffs/backend-to-frontend/**` receiver lane.
Anatomy evidence rejects `.trellis/**`, every `outputs/**` path, generated
Markdown, absolute/escaping paths, symlinks, junctions, and reparse points.
