# Structure migration

Changing a fixed top-level directory, component ID/slot, adapter, required entry, or ownership root is a controlled structure migration.

Before changing structure:

1. Raise `structure_version` in the manifest.
2. Update the exact Directory Lock block in `SKILL.md` and the manifest's canonical tree together.
3. Update adapters, ownership declarations, verification tests, publish behavior, and migration/rollback evidence.
4. Verify both the old-to-new migration and rollback on a staged copy.
5. Publish only after all content and ownership locks pass.

A component's explicit version/content upgrade that stays inside its fixed slot changes its component revision and tree hash, not the package structure version.

## Structure v2 to v3: backend contract receiver

Structure v3 activates `what-backend-coding-should-do` only as the accountable contract receiver and assigns it `outputs/handoffs/backend-to-frontend/**`. The frontend proposal lane remains `outputs/handoffs/frontend-to-backend/**`; `backend-hard-spec` and every Backend Anatomy root remain reserved placeholders. Migration evidence must show that frontend proposal bytes are unchanged by receiver prepare/compile, each response pins the exact proposal ID/version/hash and persisted artifact bytes, and the published discovery copy passes directory and ownership checks.

Rollback to structure v2 requires first quarantining or archiving any backend-to-frontend response artifacts outside active roots, restoring the receiver slot to placeholder with no active output root, removing only the v3 receiver-controlled files from the manifest/tree, and then republishing from authoritative source. Rollback must not delete or rewrite frontend proposal artifacts, backend authority references, or BP truth; those remain evidence for a later forward migration.

## Structure v3 to v4: delivery truth gates and atomic entrypoint

Structure v4 adds the root `scripts/pomaster.py` entrypoint and its durable transaction helper, the Frontend action-responsibility, React AST content, predevelopment confirmation, and P2 truth-gate scripts, plus the orchestrator-owned `outputs/.pomaster/**` journal/lock root. The Frontend component still owns its existing output roots; BP and the Backend receiver remain read-only inputs to orchestration. Migration requires regenerating the typed responsibility matrix and confirmation before P2, scanning a current UI content truth map before P5/P7, and writing `08_current-state.yaml` only as the last transaction commit marker. Legacy v3 consumers missing any required gate receive `MIGRATION_REQUIRED`/blocked rather than Ready.

Rollback to v3 first runs `pomaster.py recover --confirm` until no active journal remains, archives v4-only matrix/confirmation/P2/content/current-state artifacts outside active roots, removes only `outputs/.pomaster/**`, restores the v3 manifest/Directory Lock and script set, and republishes from the authoritative package. Rollback must never synthesize a P2 receipt, preserve a stale current-state as authoritative, edit BP truth, or rewrite Backend receiver evidence.
