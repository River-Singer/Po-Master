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

## Structure v4 to v5: role components and intent router

Structure v5 expands `fixed_component_ids` from five to nine by adding four **role components** — `what-architect-should-do`, `what-tester-should-do`, `what-designer-should-do`, `what-documenter-should-do`. Role components are `active` status with `sync_policy: authoritative-package-source`, hold `components/<role>/skills/` sub-skill catalogs, and carry **no `outputs/**` write authority** (`active_roots: []`, no `reserved_roots`). They own the SOP-node-scoped skill collections (`sop-node-map.md`) that would otherwise sit without an authoritative parent. v5 also adds the intent-routing manifest (`references/skill-index.md`, `references/sop-node-map.md`, `references/skill-catalog-contract.md`) and the read-only router at `scripts/router.py`; `references/skills/**` is retained for cross-cutting X-EXT / X-META / X-REF skills that lack a natural role owner (empty in PR-1).

Structural additions:

- Four new role components under `components/<role>/`, each with `SKILL.md` and `skills/` subtree. PR-1 seeds:
  - `what-architect-should-do/skills/check-project-structure/`
  - `what-tester-should-do/skills/frontend-quality-architecture-gate/` (含原始 config/references/scripts/templates)
  - `what-tester-should-do/skills/debug-mode/`
  - `what-designer-should-do/skills/.gitkeep`（PR-2 起挂 6 个视觉 skill）
  - `what-documenter-should-do/skills/.gitkeep`（PR-2 起挂 7-8 个交付物 skill）

  Sub-skill `SKILL.md` files are Chinese-native (upstream English sources translated + verified in-tree; no shadow `.zh.md` files kept).

- Four new adapters at `adapters/<role>.md`, each narrowing ownership to `no outputs/** authority` and enforcing `manual_invoke_only` on sub-skill scripts. Each adapter also explicitly directs sub-skill invocations to write their `report.md` + `summary.html` to `outputs/skill-invocations/<t>-<skill-id>/`.

- New `references/sop-node-map.md`: nine vertical SOP nodes (N0–N8) plus four cross-cutting streams (X-DBG, X-EXT, X-META, X-REF) with the P-gate hook table and glossary. Nodes are **hooks for intent recommendation only**; P-gate definitions are unchanged.
- New `references/skill-catalog-contract.md`: catalog rules (read-only, no governance-sync, no auto-invoke, Chinese-native SKILL.md, `outputs/skill-invocations/<t>-<skill-id>/` output contract).
- New `references/skill-index.md`: machine-readable per-skill trigger keywords, node membership, `owner_component`, external dependency warnings, and overlaps annotations.
- New `references/skills/`: retained for cross-cutting X-EXT / X-META / X-REF skills; contains only `.gitkeep` in PR-1.
- New `scripts/router.py`: read-only thin dispatcher; input `--intent`, output JSON recommendation carrying `execution_hint: manual_invoke_only`. It never writes disk, never invokes a skill, never persists routing state.
- New `tests/contracts/test_router_contract.py` + `tests/integration/test_router_e2e.py`: contract and end-to-end checks pinned to the three PR-1 pilot skills and asserting the correct `owner_component`.

Orchestrator ownership additions:

- `orchestrator_ownership.active_roots` gains `outputs/skill-invocations` — the shared root for every sub-skill invocation directory (`outputs/skill-invocations/<YYYYMMDD-HHMMSS>-<skill-id>/`). This root does not overlap any component's active or reserved roots; role components carry `active_roots: []` and never claim it directly.

Contract text changes:

- `references/component-contract.md`: replace the flat "exactly five stable component IDs" text with the two-class model (five core IDs with `outputs/**` authority + N role IDs without).
- `references/output-ownership.md`: append a role-components row declaring `active_roots: []` and prohibiting write authority; document that role sub-skills write into `outputs/skill-invocations/` which is orchestrator-owned, not role-owned.

Migration requires: bump `structure_version` from 4 to 5 in the manifest; extend `fixed_component_ids` from five to nine (five core first, then four roles); extend `structure.controlled_children` with every new path (adapters, references, references/skills, scripts, tests, components/<role>, components/<role>/skills, and each sub-skill directory); add four new component entries to `components[]` with `status: active`, `sync_policy: authoritative-package-source`, `output_ownership.active_roots: []`, `content_locks: []`; add `outputs/skill-invocations` to `orchestrator_ownership.active_roots`; rebuild `canonical_tree_sha256` from the updated `SKILL.md` Directory Lock block; update `scripts/verify_directory_lock.py` to accept `structure_version == 5`. All existing `content_locks` byte hashes on core vendored zones must remain untouched.

Rollback to v4 requires removing the four role component directories and their sub-skill contents (with `--confirm` since they contain vendored external skill packages); removing `references/skill-index.md`, `references/sop-node-map.md`, `references/skill-catalog-contract.md`, `references/skills/`, `scripts/router.py`, and the two new test files; reverting `fixed_component_ids` to five and every `controlled_children` entry that was added; removing `outputs/skill-invocations` from `orchestrator_ownership.active_roots`; restoring the v4 `canonical_tree_sha256`; restoring the v4 `SKILL.md` Directory Lock block and its intro text; reverting `verify_directory_lock.py` to check `structure_version == 4`; restoring the v4 `component-contract.md` and `output-ownership.md` text.

Because role components own no `outputs/**` and no vendored zone was touched, rollback does not require artifact quarantine. The pomaster core components, their vendored zones, and Trellis remain unaffected either way.
