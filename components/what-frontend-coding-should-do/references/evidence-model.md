# Evidence model

## Fact shape

Every rendered entity carries:

```json
{
  "id": "REQ-F-ORDER-EXPORT",
  "status": "current",
  "confidence": "verified",
  "sources": ["SRC-PRODUCT", "SRC-REPO"],
  "last_verified_at": "2026-07-14"
}
```

Allowed status values are `current`, `intended`, `gap`, `conflict`, and `deprecated`. Allowed confidence values are `verified`, `confirmed`, `inferred`, and `unverified`.

- `current`: observed current behavior or repository/runtime fact.
- `intended`: target behavior supported by product authority but not yet current.
- `gap`: required information or behavior is absent or not established.
- `conflict`: authorities disagree; include owner and blocked scope.
- `deprecated`: retained only to explain a live migration or replacement.

Confidence never replaces authority. `verified` requires reproducible repository/runtime/test evidence. `confirmed` requires an owning human or approved artifact. `inferred` and `unverified` must remain visibly qualified.

## Authority boundaries

- BP/product owners decide goals, roles, business semantics, scope, and acceptance.
- API owners decide transport contracts, enums, errors, auth, concurrency, and versioning.
- Approved design systems or design owners decide design facts.
- Repository and runtime observations decide only current implementation facts.
- Tests prove only their exercised behavior and version.
- Governance providers decide engineering rules; anatomy outputs never restate them.

When two baseline authorities conflict, record `conflict` and stop the affected slice. Do not choose by recency or confidence score.

## Source records

Give every source a stable ID, type, immutable or reviewable reference, authority (`authoritative`, `approved-input`, `observed`, or `inferred`), and optional version/hash. Never place credentials, tokens, private payloads, or absolute workstation paths in source references.

## Lifecycle mapping

Directional handoff status maps to governance lifecycle without creating a second state machine:

| Handoff | Governance lifecycle |
| --- | --- |
| `proposal` | Draft |
| `confirmed` | Candidate |
| `baseline` | Baseline |
| `changed` | Controlled Change |

Only an accountable owner can promote the status. Automation validates evidence and consistency; it does not approve.

