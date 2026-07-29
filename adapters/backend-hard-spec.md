# backend-hard-spec adapter

Load the vendored provider for ordinary backend development and maintenance.
Verify its 71-file content lock before reading its complete `SKILL.md`. Return
`load_state: loaded` with `changed`, `already_current`, or `blocked` according
to the governance result; use `not_applicable` with `decision: null` for
unrelated or receiver-only frontend-proposal review.

Use PoMaster governance sync for managed projects. It is dry-run by default,
invokes immutable `scripts/inject.py` only against staging, recursively
preserves stack paths, and records:

- provider catalog/install integrity in `.provider-lock.json`;
- last-installed/current/incoming hashes in
  `.trellis/spec/backend/.pomaster-baseline.json`.

If `.trellis/spec/backend/**` already exists without trusted state, stop at
migration preflight. Never silently adopt, overwrite, or move those bytes.

The only active root is the provider-managed file set under
`.trellis/spec/backend/**`. Never write `.trellis/spec/backend-project/**`,
`.trellis/spec/guides/**`, `outputs/**`, Trellis hooks/runtime, or provider
authoring templates. The five-layer chain is BP facts → universal backend
baseline → project backend overlay → outputs/handoffs evidence → lifecycle-
compiled backend guides.
