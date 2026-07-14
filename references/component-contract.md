# Component contract

PoMaster has exactly five stable component IDs. A run records every ID with one load state:

- `loaded`: the component entry was loaded and may return `changed`, `already_current`, `no_relevant_impact`, or `blocked`.
- `not_applicable`: task/diff routing proved the domain unrelated; `decision` is null.
- `unavailable`: the intended active component is not installed or not yet published; `decision` is null.
- `placeholder`: the slot is intentionally reserved; `decision` is null.

For vendored components, verify byte integrity, read the complete original `SKILL.md`, and only then apply the adapter. An adapter may narrow output ownership and integrate receipts, but it cannot replace or edit the original workflow. Load only task-relevant references after the original entry selects them.

The fixed IDs are `frontend-hard-spec`, `backend-hard-spec`, `what-bp-should-do`, `what-frontend-coding-should-do`, and `what-backend-coding-should-do`. Never reuse an ID for another domain.
