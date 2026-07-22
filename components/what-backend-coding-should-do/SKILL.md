---
name: what-backend-coding-should-do
description: Receive and review an exact frontend contract proposal, then emit a backend-owned change request, rejection, confirmation, baseline reference, or controlled-change response. This receiver-only component does not plan or inspect backend implementation.
---

# Backend Contract Receiver

Use this component only when an accountable Backend/API/Architecture owner is
receiving a compiled `frontend-backend-contract`. Return `load_state: loaded`.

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

This delivery is receiver-only. Do not produce backend implementation plans,
database or schema migrations, repository scans, runtime evidence,
maintenance/anatomy output, `outputs/BACKEND-ANATOMY.md`, or
`outputs/backend-anatomy/**`. `backend-hard-spec` remains a separate
placeholder and cannot be used to grant project architecture authority.
