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
rules, and never touch `.trellis/spec/backend-project/**`, guides, outputs, or
the preserved backend receiver lane.

## Structure-v7 rollback

Consumer rollback first recovers any active transaction. Remove
provider-managed backend baseline files only when current hashes still equal
last-installed hashes; drift blocks deletion. Remove canonical backend guides
only after marker/frontmatter/source/body verification. Restore legacy guide
bytes only from the migration archive/hash manifest, and preserve
`outputs/handoffs/backend-to-frontend/**`, BP truth, frontend proposals,
receiver receipts, project overlays, and all drifted evidence.

Package rollback restores the complete structure-v6 snapshot as one revision:
provider placeholder, receiver-only lifecycle tree, manifest ownership and
controlled children, Directory Lock/tree hash, accepted structure version,
adapters/docs/tests, and published copy. Remove only v7-added package files.
Then run directory lock, ownership, and receiver regression before
republishing. Do not attempt a partial manifest-only rollback.
