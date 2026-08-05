# Spec Directories and Guides

Use `.trellis/spec/frontend/` and `.trellis/spec/backend/` for code-development
specifications. Use `.trellis/spec/guides/**` for project-facing reading
surfaces: project overview, thinking guides, and component-compiled living
manuals. Task-local machine evidence remains under `outputs/**`.

The split is an ownership boundary, not only a directory convention:

- `.trellis/spec/frontend/**` and `.trellis/spec/backend/**` are **writable
  project spec directories**. The hard-spec providers perform an initial
  injection of the universal protocol starter set (frontend: `index.md` + 45 flat
  protocols; backend: universal protocols + stack overlays + profile), and the
  project then incrementally adds its own spec files alongside them. Native
  `trellis-update-spec`, implementation agents, and maintain flows may write
  project spec files here.
- **A project maintains its spec by editing the numbered protocol files in
  place.** A new project-specific spec file MUST NOT be created for a rule that
  has an owning topic among the seeded protocols - use the topic-to-protocol
  routing table in each lane's `index.md` to find the target file. Splitting
  rules into parallel `*-project.md` files fragments the spec and the
  task-injection matrix never loads them.
- Seeding is **non-destructive**: re-running fills only genuinely missing
  protocol files and never overwrites an existing one, so in-place project rules
  survive. Project-added files are likewise preserved byte-for-byte. There is no
  immutable baseline, no `.provider-lock.json` / `.pomaster-baseline.json` state,
  and no drift block.
- `--refresh-protocols` deliberately overwrites existing protocol files with
  current provider bytes, discarding in-place project edits. It is opt-in and
  never part of a routine seed.
- `.trellis/spec/guides/**` is outside the provider injection path entirely. It
  is the durable human-readable reading surface, not a provider baseline and not
  an automatic implementation context.
- A rule believed to apply across projects is proposed to the relevant
  hard-spec authoring source and reviewed against universal admission criteria
  before it joins the seeded set. It is never promoted by copying a project spec
  file into the provider assets.
- Only when a rule has no owning topic in the seeded protocol set may a new spec
  file be added, and then the lane's `index.md` must be updated in the same
  change so the bidirectional index stays complete.
- `.trellis/spec/guides/<lane>/*.md` single-file living manuals are
  component-compiled by their owner (`what-frontend-coding-should-do`
  prepare/maintain, `what-backend-coding-should-do` prepare/maintain,
  `what-bp-should-do` compile), carry a `POMASTER-GENERATED` marker, a
  `Source-Digest` header, a `Body-SHA256` header, and YAML frontmatter
  (`id`/`owner`/`authority`/`status`) validated against an exact manifest root
  by `validate_output_ownership.py`. They are rebuilt deterministically from
  machine sources under `outputs/**`, never edited in place. The provider
  injection path never touches them.

Standard Trellis task loading uses `task.py add-context` for the current task's
`implement.jsonl` and `check.jsonl`. `spec-manifest.jsonl` is retained only as
compatibility metadata for customized/legacy consumers and does not establish
automatic loading in unmodified Trellis.

## Optional seed

The executable contract is `scripts/governance_sync.py`. It invokes the selected
provider's original `inject.py` against a staging project, then copies **missing**
provider protocol files into the real project one file at a time.

- Missing provider files are seeded (`seeded_missing_files`).
- Protocol files the project edited in place are preserved and reported as
  `project_edited_protocols` (unless `--refresh-protocols` is passed).
- Files the project added are preserved and reported as
  `preserved_project_files`.
- Leftover pre-migration `.provider-lock.json` / `.pomaster-baseline.json` files
  are removed and reported as `legacy_state_removed`.
- Guides, outputs, hooks, runtime, and Trellis task bytes are never touched.

Default invocation is a no-write preview; `--confirm` performs the writes. The
incoming provider catalog is still shape-checked so a malformed provider fails
fast, and a post-write verification confirms each provider file landed correctly
(restoring `spec-manifest.jsonl` if it does not). The original provider keeps its
dry-run/explicit-confirm boundary.

## Runtime Enforcement

Seeding only lands the bytes on disk. The main agent still has to read them.
That runtime enforcement layer lives in `scripts/install_spec_enforcement.py`,
which patches two files inside a consumer project (not pomaster itself):

1. `.claude/hooks/session-start.py` - the SessionStart hook then emits
   `<spec-tldr>` and `<spec-bound>` blocks alongside every session's
   `additionalContext` payload.
2. `.trellis/scripts/task.py` - gains a `bind-spec <task> <id>...` subcommand
   that records the protocol IDs bound to a task in
   `task.json.spec_binding.protocols`, with `bound_at` / `bound_by` provenance.

`<spec-tldr>` covers frontend `master:*-protocol` protocols (priority and
MUST / MUST NOT parsed from the flat no-frontmatter body), backend
`backend:*-protocol` universal protocols, and `backend-stack:*` overlays
(frontmatter `criticality/injection_mode/stages/triggers/requires`; overlay
bullets fold `## Rules` into MUST). `<spec-bound>` resolves either layer by ID
prefix and enforces a 32 KB soft byte budget across inlined bodies - anything
above the budget renders as a one-line pointer telling the agent to read the
on-disk file directly, so the SessionStart payload stays bounded even when a task
binds many protocols.

`bind-spec` accepts `master:<slug>-protocol`, `backend:<slug>-protocol`, and
`backend-stack:<slug>` prefixes; it rejects any ID whose spec layer directory
already exists but whose file cannot be resolved before it silently pollutes a
binding.
