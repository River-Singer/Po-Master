# Spec Baselines and Guides

Use `.trellis/spec/frontend/` and `.trellis/spec/backend/` only for managed
code-development specifications and provider baselines. Use
`.trellis/spec/guides/**` for project-facing knowledge: business facts,
project overview, architecture decisions, stable learned contracts, and
component-compiled living manuals. Task-local machine evidence remains under
`outputs/**`.

The split is an ownership boundary, not only a directory convention:

- `.trellis/spec/frontend/**` is a read-only installed frontend code-spec
  dependency. Native `trellis-update-spec`, implementation agents, and maintain
  flows must not patch it directly.
- `.trellis/spec/backend/**` is a read-only recursive backend code-spec install
  of `assets/universal/** + assets/stacks/**`. `.provider-lock.json` attests the
  provider catalog/install; `.pomaster-baseline.json` independently records
  last-installed/current/incoming bytes for safe upgrades.
- `.trellis/spec/guides/**` is outside both governance transactions. It is the
  durable human-readable project knowledge surface, not a provider baseline and
  not an automatic implementation context.
- A rule believed to apply across projects is proposed to the relevant
  hard-spec authoring source, reviewed against universal admission criteria,
  then installed by governance-sync. It is never promoted by copying a local
  guide into the baseline.
- `.trellis/spec/guides/<lane>/*.md` single-file living manuals are
  component-compiled by their owner (`what-frontend-coding-should-do`
  prepare/maintain, `what-backend-coding-should-do` prepare/maintain,
  `what-bp-should-do` compile), carry a `POMASTER-GENERATED` marker, a
  `Source-Digest` header, a `Body-SHA256` header, and YAML frontmatter
  (`id`/`owner`/`authority`/`status`) validated against an exact manifest root
  by `validate_output_ownership.py`. They are rebuilt deterministically from
  machine sources under `outputs/**`, never edited in place. Governance sync
  never touches them.

Standard Trellis task loading uses `task.py add-context` for the current task's
`implement.jsonl` and `check.jsonl`. `spec-manifest.jsonl` is retained only as
compatibility metadata for customized/legacy consumers and does not establish
automatic loading in unmodified Trellis.

For governance sync, compare:

1. last-installed baseline hash;
2. current project baseline-file hash;
3. incoming vendored baseline hash.

Replace a baseline file only when (2) equals (1). Otherwise report drift and
stop; never move or overwrite guides or output evidence. The original provider
keeps its dry-run/explicit-confirm boundary.

The executable contract is `scripts/governance_sync.py`. It invokes the
selected immutable provider's original `inject.py` only against a staging
project, then applies the result after validation. Last-installed state lives
inside the selected managed baseline as `.pomaster-baseline.json` and contains
schema version, provider identity, incoming baseline tree hash, and the managed
relative-path-to-SHA-256 map. The state is updated in the same
baseline-directory replacement as the managed files. Backend is stricter on
first adoption: any pre-existing backend tree without trusted state is
migration-required even when bytes appear equal.

Default invocation is a no-write preview. `--confirm` performs a sibling-staged
baseline directory replacement and atomically updates `spec-manifest.jsonl`;
metadata failure restores the previous directory and manifest. Removed managed
files require an explicit migration. Guides, outputs, hooks, runtime, and
Trellis task bytes are outside the transaction.

## Runtime Enforcement (Structure v8/v9)

Governance sync only lands the bytes on disk. The main agent still has to read
them. That runtime enforcement layer lives in `scripts/install_spec_enforcement.py`,
which patches two files inside a consumer project (not pomaster itself):

1. `.claude/hooks/session-start.py` - the SessionStart hook then emits
   `<spec-tldr>` and `<spec-bound>` blocks alongside every session's
   `additionalContext` payload.
2. `.trellis/scripts/task.py` - gains a `bind-spec <task> <id>...` subcommand
   that records the protocol IDs bound to a task in
   `task.json.spec_binding.protocols`, with `bound_at` / `bound_by` provenance.

Structure v8 introduced this layer for frontend only (`master:*-protocol`).
Structure v9 extends the same helpers to backend: `<spec-tldr>` now covers
`backend:*-protocol` universal protocols and `backend-stack:*` overlays;
`<spec-bound>` resolves either layer by ID prefix. Backend protocol MUST /
MUST NOT bullets are parsed from the body (`## MUST` / `## MUST NOT` H2
sections) rather than frontmatter, because the backend frontmatter schema has
`criticality/injection_mode/stages/triggers/requires` instead of
`must/must_not/scope_hint`; overlay bullets fold `## Rules` into MUST.
`<spec-bound>` enforces a 32 KB soft byte budget across inlined bodies -
anything above the budget renders as a one-line pointer telling the agent to
read the on-disk file directly, so the SessionStart payload stays bounded even
when a task binds many backend protocols.

`bind-spec` accepts `master:<slug>-protocol`, `backend:<slug>-protocol`, and
`backend-stack:<slug>` prefixes; it rejects any ID whose spec layer directory
already exists but whose file cannot be resolved before it silently pollutes a
binding.
