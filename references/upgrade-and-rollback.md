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

The optional re-seed (`scripts/governance_sync.py`) is the convenience path for
a managed consumer; the vendored injector may also be run directly. Preview
first. A pre-existing `.trellis/spec/backend/**` is adopted as-is: provider
protocol/overlay files are refreshed and project-added spec files are preserved
byte-for-byte, so there is no migration block and no drift block. Never touch
guides, outputs, hooks/runtime, or the preserved backend receiver lane.

> **Historical note.** The sections below describe the structure v7-v10
> provider-lock era, when `.trellis/spec/{frontend,backend}/` were immutable
> hash-locked baselines guarded by `.provider-lock.json` +
> `.pomaster-baseline.json` and a three-way drift block. That model was removed
> by the writable-spec migration (see `.trellis/spec/pomaster/structure-history.md`);
> those two files are no longer written and are deleted on re-seed. The sections
> are retained as upgrade/rollback history for consumers still on old snapshots.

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

## Structure v9/v10 frontend provider-lock upgrade

Structure v10 gives the frontend-hard-spec provider the same machine-contract
layer backend has had since v7: `.provider-lock.json`, `--verify-installed`
byte-exact verification, atomic install with rollback, symlink/reparse-point
defense, and REASON_RE integrity in `--curate-task` reasons. The frontend
protocol bodies (12 required sections) and 5-field frontmatter are unchanged
from v8 - v10 is injector-mechanism only.

To upgrade an existing consumer from v9 to v10:

1. Run `python .../pomaster/scripts/governance_sync.py --project-root <p>`
   (dry-run). Frontend already had `recursive=True` since v9, so the only new
   tracked file is `.provider-lock.json`; it appears under
   `newly_tracked_files` and `changed_baseline_files`. No `migration_required`
   block (frontend's `.pomaster-baseline.json` state is forward-compatible).
2. Run the same command with `--confirm`. The vendored `inject.py` writes all
   50 provider files + `.provider-lock.json` atomically and verifies the
   staged install byte-exactly before commit.
3. To verify an already-installed baseline without writing, run the vendored
   `components/frontend-hard-spec/scripts/inject.py --project-root <p>
   --verify-installed`.

To roll back v10 to v9 on a consumer: delete
`.trellis/spec/frontend/.provider-lock.json` (v9 had no such file). The
`.pomaster-baseline.json` state is forward-compatible - v9 simply ignores the
extra `.provider-lock.json` entry. Frontend protocol bodies are identical
v9/v10.

Rolling v10 back to v9 in pomaster itself: revert `structure_version` 10 -> 9
in `manifests/components.lock.yaml`, revert `!= 10` -> `!= 9` in
`scripts/verify_directory_lock.py`, revert `assertEqual(10, ...)` ->
`assertEqual(9, ...)` in `tests/contracts/test_component_integrity.py`,
restore `components/frontend-hard-spec/scripts/inject.py` from git (v9 had
the 391-line `shutil.copy2` version), revert the frontend
`requires_provider_lock=True` / `_validate_frontend_baseline` json-exclusion
/ `_verify_backend_install` parameterization in `scripts/governance_sync.py`,
revert the frontend-hard-spec `content_locks[0]` byte_count/tree_sha256/
inject.py entry in `manifests/components.lock.yaml`, and delete
`tests/contracts/test_frontend_provider.py`. Then run
`publish_skill.py --confirm`.
