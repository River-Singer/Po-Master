# Frontend-to-backend handoff contract

## Ownership and location

Maintain only `outputs/handoffs/frontend-to-backend/**`. Use one stable `CONTRACT-ID`, authoritative owner, version, and authority mode per cross-end contract. If another repository owns the contract, keep a pinned reference/hash or link; do not create a competing baseline.

## Minimum layout

```text
outputs/handoffs/frontend-to-backend/
├─ index.yaml
├─ features/<REQ-F-ID>/
│  ├─ backend-handoff.md
│  ├─ field-mapping.yaml
│  ├─ confirmations.yaml
│  └─ integration-scenarios.yaml
├─ api/
│  ├─ index.yaml
│  ├─ openapi.yaml
│  ├─ enums.yaml
│  ├─ errors.yaml
│  ├─ mocks/<OPERATION-ID>/
│  └─ changes/
└─ verification/latest-report.yaml
```

Create only applicable files; index absent items with a reason. Avoid parallel version directories and duplicated schemas.

## Feature handoff

Explain business context, actors, trigger, observable success, slice boundary, frontend states, backend capabilities needed, non-functional expectations, authority boundaries, linked operation/acceptance IDs, blockers, and review evidence. Describe capabilities before endpoints. An unconfirmed endpoint, field, enum, error, permission, concurrency rule, or formula remains `proposal`/`TODO_CONFIRM`.

Field mappings connect product semantics, frontend domain/view models, and authoritative schema pointers. They never override the OpenAPI transport model. Confirmations record question, proposal, affected IDs, requested owner, answer source, acceptance, and resolution artifacts. Integration scenarios cover normal and applicable non-ideal states with contract/app versions and redacted evidence.

## Four-state lifecycle

- `proposal`: discussion input; cannot pass Backend Ready.
- `confirmed`: approved candidate for a limited scope; not yet the full baseline.
- `baseline`: approved, versioned contract with accountable owner and authoritative source.
- `changed`: controlled change with previous version, impact, compatibility/migration, verification, approval, and rollback.

Mock, captured traffic, frontend types, similar pages, or chat do not promote status. A service response that conflicts with baseline creates contract drift.

## Backend Ready

Pass only when the slice's operations, schemas, enums, errors, permissions, idempotency/concurrency behavior, owners, versions, field mappings, mocks/tests, confirmations, links, and change impact are consistent with the same approved contract. An exception records owner, scope, risk, compensation, and expiry; it never approves safety, authorization, or data-integrity ambiguity.

