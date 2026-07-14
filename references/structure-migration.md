# Structure migration

Changing a fixed top-level directory, component ID/slot, adapter, required entry, or ownership root is a controlled structure migration.

Before changing structure:

1. Raise `structure_version` in the manifest.
2. Update the exact Directory Lock block in `SKILL.md` and the manifest's canonical tree together.
3. Update adapters, ownership declarations, verification tests, publish behavior, and migration/rollback evidence.
4. Verify both the old-to-new migration and rollback on a staged copy.
5. Publish only after all content and ownership locks pass.

A component's explicit version/content upgrade that stays inside its fixed slot changes its component revision and tree hash, not the package structure version.
