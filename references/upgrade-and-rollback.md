# Upgrade and rollback

Upgrade an immutable component only from an explicitly supplied source snapshot. `scripts/sync_component.py` must reject symlinks, stage a byte-for-byte copy, compute the sorted path/file SHA-256 lock, show additions/deletions/changes, and write nothing until `--confirm` is present.

On confirmation, replace the whole selected zone and its lock metadata as one recoverable operation. If lock writing or post-replacement verification fails, restore both the previous zone and previous manifest. Then verify and republish the whole PoMaster package.

Use a known old source revision or Git revision for rollback and run the same transaction. Do not keep backup directories inside a component or treat an unpinned "latest" directory as a reproducible revision.
