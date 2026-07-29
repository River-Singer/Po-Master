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

## Runtime enforcement (structure v9)

Since structure v9 (see `.trellis/spec/pomaster/structure-history.md`), the
installed backend baseline flows through the same spec-enforcement injection
path as frontend. In every consumer project that has run
`scripts/install_spec_enforcement.py --confirm`, each SessionStart hook emits
two blocks into `additionalContext`:

- `<spec-tldr>` — MUST / MUST NOT summary of every installed protocol across
  `.trellis/spec/frontend/*.md` (`master:*-protocol`),
  `.trellis/spec/backend/**/*-protocol.md` (`backend:*-protocol`), and every
  overlay under `.trellis/spec/backend/**/*-overlay.md` (`backend-stack:*`).
  Frontend TL;DR bullets come from frontmatter; backend TL;DR bullets are
  parsed from the body's `## MUST` / `## MUST NOT` sections; overlay TL;DR
  bullets fold the `## Rules` section into MUST.
- `<spec-bound>` — the full body of every protocol listed in the active task's
  `task.json.spec_binding.protocols`. Bind IDs with
  `python .trellis/scripts/task.py bind-spec <task> <id>...`, where each `<id>`
  is `master:<slug>-protocol`, `backend:<slug>-protocol`, or
  `backend-stack:<slug>`. Total `<spec-bound>` body size is capped at 32 KB;
  bodies above the budget are replaced with one-line pointers so the agent
  reads the on-disk file directly.

`bind-spec` refuses IDs with unknown prefixes, refuses malformed suffixes, and
(once the corresponding spec layer directory exists) refuses IDs that do not
resolve to an installed protocol file — so you cannot accidentally bind a
ghost ID or a `master:` typo of a `backend:` ID.
