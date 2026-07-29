# Spec baseline and overlay

Use `.trellis/spec/frontend/` for the managed universal frontend-hard-spec baseline and `.trellis/spec/frontend-project/` for project-learned frontend contracts maintained by native `trellis-update-spec`. Apply the equivalent split to backend only after its placeholder becomes an active provider.

The split is an ownership boundary, not only a directory convention:

- `.trellis/spec/frontend/*.md` is a read-only installed dependency. Native `trellis-update-spec`, implementation agents, and maintain flows must not patch it.
- `.trellis/spec/frontend-project/**` is the only frontend destination for project choices, discovered repository facts, thresholds, field/API contracts, exceptions, and local practices.
- A rule believed to apply across projects is proposed to the frontend-hard-spec authoring source, reviewed against universal admission criteria, then installed by governance-sync. It is never promoted by copying a local overlay file into the baseline.
- `.trellis/spec/guides/<lane>/*.md` single-file living manuals are neither a universal baseline nor a project overlay. They are component-compiled by their owner (`what-frontend-coding-should-do` prepare/maintain, `what-bp-should-do` compile), carry a `POMASTER-GENERATED` marker, a `Source-Digest` header, a `Body-SHA256` header, and a YAML frontmatter (`owner`/`authority`/`status`) validated by `validate_output_ownership.py`. They are rebuilt deterministically from machine sources under `outputs/**`, never edited in place. Governance-sync never touches them.

Standard Trellis task loading uses `task.py add-context` for the current task's `implement.jsonl` and `check.jsonl`. `spec-manifest.jsonl` is retained only as compatibility metadata for customized/legacy consumers and does not establish automatic loading in unmodified Trellis.

For governance sync, compare:

1. last-installed baseline hash;
2. current project baseline-file hash;
3. incoming vendored baseline hash.

Replace a baseline file only when (2) equals (1). Otherwise report drift and stop; never move or overwrite project overlay knowledge. The original provider keeps its dry-run/explicit-confirm boundary.

The executable contract is `scripts/governance_sync.py`. It invokes the immutable provider's original `inject.py` only against a staging project, then applies the result after validation. Last-installed state lives at `.trellis/spec/frontend/.pomaster-baseline.json` and contains schema version, provider identity, incoming baseline tree hash, and the managed filename-to-SHA-256 map. The state is updated in the same baseline-directory replacement as the managed files. A missing state may adopt only absent files or existing files already byte-identical to incoming; a different pre-existing file blocks.

Default invocation is a no-write preview. `--confirm` performs a sibling-staged baseline directory replacement and atomically updates `spec-manifest.jsonl`; metadata failure restores the previous directory and manifest. Removed managed files require an explicit migration. `.trellis/spec/frontend-project/**` is a sibling outside the transaction and is never touched.
