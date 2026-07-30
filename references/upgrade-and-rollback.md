# Upgrade and rollback

Upgrade an immutable component only from an explicitly supplied source snapshot. `scripts/sync_component.py` must reject symlinks, stage a byte-for-byte copy, compute the sorted path/file SHA-256 lock, show additions/deletions/changes, and write nothing until `--confirm` is present.

On confirmation, replace the whole selected zone and its lock metadata as one recoverable operation. If lock writing or post-replacement verification fails, restore both the previous zone and previous manifest. Then verify and republish the whole PoMaster package.

Use a known old source revision or Git revision for rollback and run the same transaction. Do not keep backup directories inside a component or treat an unpinned "latest" directory as a reproducible revision.

## Backend provider upgrade

The backend provider source lock executes the publication allowlist
`README.md`, `SKILL.md`, `assets/**`, and `scripts/inject.py`; generated
`__pycache__`, `.pyc`, and `.pyo` files are excluded. Review additions,
deletions, and changes against that release set before changing its 71-file
lock. Consumer runtime installation remains only
`assets/universal/** + assets/stacks/**`.

Governance sync is the only confirmed install/upgrade path for a managed
consumer. Preview first. A pre-existing `.trellis/spec/backend/**` without
trusted `.pomaster-baseline.json` blocks for migration classification; local
drift or incoming removal also blocks. Never overwrite or auto-move project
knowledge, and never touch guides, outputs, hooks/runtime, or the preserved
backend receiver lane.

## Structure-v7 rollback

Consumer rollback first recovers any active transaction. Remove
provider-managed backend baseline files only when current hashes still equal
last-installed hashes; drift blocks deletion. Remove canonical backend guides
only after marker/frontmatter/source/body verification. Restore legacy guide
bytes only from the migration archive/hash manifest, and preserve
`outputs/handoffs/backend-to-frontend/**`, BP truth, frontend proposals,
receiver receipts, project guides, and all drifted evidence.

Package rollback restores the complete structure-v6 snapshot as one revision:
provider placeholder, receiver-only lifecycle tree, manifest ownership and
controlled children, Directory Lock/tree hash, accepted structure version,
adapters/docs/tests, and published copy. Remove only v7-added package files.
Then run directory lock, ownership, and receiver regression before
republishing. Do not attempt a partial manifest-only rollback.

## Structure v8/v9 spec-enforcement upgrade

Structure v8 introduced `scripts/install_spec_enforcement.py`, which patches
a consumer project's `.claude/hooks/session-start.py` and
`.trellis/scripts/task.py` to emit `<spec-tldr>` / `<spec-bound>` in every
SessionStart and register a `bind-spec` subcommand. Structure v9 extends the
same helpers to cover backend (`backend:*-protocol` + `backend-stack:*`) in
addition to frontend (`master:*-protocol`).

To upgrade an existing consumer from v8 to v9:

1. Run `python .../pomaster/scripts/governance_sync.py --project-root <p>
   --provider backend-hard-spec` (dry-run). If the project has a pre-v9
   backend directory without `.pomaster-baseline.json`, this blocks with
   `migration_required: true` and lists every existing file — treat that as
   a manual migration checklist (move stable project knowledge into
   `.trellis/spec/guides/**`, move task evidence into `outputs/**`, then delete
   or replace the rest).
2. Run the same command with `--confirm` — installs 33 protocols + 14
   overlays + 1 profile + `.provider-lock.json` + `.pomaster-baseline.json`.
3. Run `python .../pomaster/scripts/install_spec_enforcement.py
   --project-root <p> --confirm`. The patcher is idempotent (marker-block
   replace, not append) and takes `.pomaster-backup` snapshots of both
   target files. Existing `spec_binding` blocks on task.json are untouched;
   IDs bound under v8 continue to resolve because the frontend path is
   backward-compatible.
4. To bind backend protocols to a task, run `python .trellis/scripts/task.py
   bind-spec <task> backend:<slug>-protocol backend-stack:<slug> ...`.
   `bind-spec` rejects IDs that do not resolve to installed files once the
   corresponding spec layer directory exists.

To roll back v9 to v8 on a consumer: restore both `.pomaster-backup` files
(hook + task.py) — the SessionStart hook reverts to the v8 frontend-only
helper and `bind-spec` reverts to the `master:`-only prefix check. Backend
files installed under `.trellis/spec/backend/` remain on disk (they are
already valid v7 provider bytes); to remove them run `governance_sync` with
the pre-v9 provider snapshot bytes and inspect the resulting drift report.

Rolling v9 back to v8 in pomaster itself: revert `structure_version` in
`manifests/components.lock.yaml` from 9 to 8, revert the matching check in
`scripts/verify_directory_lock.py`, revert the assertion in
`tests/contracts/test_component_integrity.py`, and revert
`scripts/install_spec_enforcement.py` to the frontend-only body. All four
changes are string swaps; no vendored content locks are affected. Then run
`publish_skill.py --confirm` to sync `.agents/skills/pomaster/`.
