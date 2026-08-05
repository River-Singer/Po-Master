# backend-hard-spec adapter

Load the vendored provider for ordinary backend development and maintenance.
Verify its 71-file content lock before reading its complete `SKILL.md`. Return
`load_state: loaded` with `changed`, `already_current`, or `blocked` according
to the governance result; use `not_applicable` with `decision: null` for
unrelated or receiver-only frontend-proposal review.

Use PoMaster's optional re-seed for managed projects. It is dry-run by default,
invokes the vendored `scripts/inject.py` only against staging, recursively
preserves stack paths, and:

- seeds only genuinely MISSING protocol / overlay / profile files and never
  overwrites an existing one (`--refresh-protocols` opts into overwriting);
- preserves in-place protocol edits (reported as `project_edited_protocols`) and
  every project-added spec file byte-for-byte (`preserved_project_files`);
- writes no `.provider-lock.json` or last-installed state, and removes stale
  pre-migration lock/state files.

If `.trellis/spec/backend/**` already exists, it is adopted as-is: missing provider
files are seeded and everything already present is left alone. There is no
migration preflight block and no drift block.

**Backend spec maintenance MUST edit the matching numbered protocol / overlay file
in place; a parallel project file MUST NOT be created.** Use the topic-to-protocol
routing table in `index.md` to pick the target (data model -> 15, transactions ->
20, permissions -> 17, MyBatis specifics -> `stacks/mybatis/...`).

The provider owns only the protocol / overlay / profile files it seeds under
`.trellis/spec/backend/**`; that directory is a **writable project spec
directory**; project rules live inside those numbered protocol files and any
project-added files there belong to the project. Never write
`.trellis/spec/guides/**`, `outputs/**`, Trellis hooks/runtime, or provider
authoring templates. The authority chain is BP facts → backend spec directory
(seeded universal rules + project-added conventions) → outputs/handoffs evidence
→ guides/lifecycle manuals.

## Runtime enforcement

The seeded backend protocols flow through the same spec-enforcement injection
path as frontend. In every consumer project that has run
`scripts/install_spec_enforcement.py --confirm`, each SessionStart hook emits
two blocks into `additionalContext`:

- `<spec-tldr>` — MUST / MUST NOT summary of every seeded protocol across
  `.trellis/spec/frontend/*.md` (`master:*-protocol`),
  `.trellis/spec/backend/**/*-protocol.md` (`backend:*-protocol`), and every
  overlay under `.trellis/spec/backend/**/*-overlay.md` (`backend-stack:*`).
  Frontend TL;DR bullets are parsed from the flat no-frontmatter body; backend
  TL;DR bullets are parsed from the body's `## MUST` / `## MUST NOT` sections;
  overlay TL;DR bullets fold the `## Rules` section into MUST.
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
