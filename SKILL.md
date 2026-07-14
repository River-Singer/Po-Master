---
name: pomaster
description: Orchestrate enterprise product delivery from BP and product blueprints through frontend or backend work, governance baseline use, cross-end handoff, and pre-commit knowledge maintenance. Use when a Trellis task involves BP discovery, product clarification, enterprise Web frontend development, future backend development, frontend-hard-spec governance sync, contract handoff, or maintaining project anatomy and delivery indexes; also use explicitly as $pomaster maintain before the Trellis Phase 3.4 commit when non-spec product or delivery knowledge may have changed.
---

# PoMaster

Coordinate five fixed product-development components without merging their rules into this entrypoint. Treat repository-root `pomaster/` as the authoritative editable package and `.agents/skills/pomaster/` as a generated discovery copy.

## Route the task

1. Read the current Trellis task, selected spec context, and relevant diff. Do not load all Trellis documentation.
2. Verify this package with `python scripts/verify_directory_lock.py` before loading a vendored component.
3. Classify each fixed component as `loaded`, `not_applicable`, `unavailable`, or `placeholder`.
4. For every loaded vendored component, load its complete original `SKILL.md` first, then apply the external PoMaster adapter. The adapter may constrain ownership but may not summarize away the original workflow.
5. Keep normative code rules in `.trellis/spec/**`; keep BP, anatomy, handoff, and indexes in the output roots owned by their components.

Use these routes:

- BP discovery or maintenance: read the complete vendored `components/what-bp-should-do/original/SKILL.md`, then apply `adapters/what-bp-should-do.md`.
- Frontend baseline install or governance sync: read the complete vendored `components/frontend-hard-spec/SKILL.md`, apply `adapters/frontend-hard-spec.md`, then use the outer `scripts/governance_sync.py` so the original injector runs only against staging and cannot overwrite local baseline drift.
- Enterprise Web implementation or anatomy maintenance: read the complete `components/what-frontend-coding-should-do/SKILL.md`, then apply `adapters/what-frontend-coding-should-do.md`.
- Backend routes: read the corresponding adapter; both backend slots are placeholders and must not claim domain work.

## Maintain before closeout

For work orchestrated through PoMaster, run the relevant component maintenance before Trellis Phase 3.4. Maintain only task/diff-affected non-spec artifacts and produce component receipts. Then use the native Trellis sequence:

```text
pomaster maintain
-> trellis-update-spec
-> Trellis Phase 3.4 commit
-> trellis-finish-work
```

Do not modify, wrap, hook, or duplicate `trellis-finish-work`, `trellis-update-spec`, `.trellis/workflow.md`, or the Trellis runtime. A task that bypasses PoMaster must invoke `$pomaster maintain` explicitly when non-spec documents need review.

## Enforce ownership and stopping conditions

- Reject writes outside the active output roots declared in `manifests/components.lock.yaml`.
- Treat reserved placeholder roots as future claims, not active write authority.
- Block when two active writers overlap, an active writer overlaps another component's reserved root, a vendored byte hash drifts, or two directional handoffs claim incompatible authoritative baselines.
- Preserve `proposal`, `confirmed`, `baseline`, and `changed` as the external mapping to Draft, Candidate, Baseline, and Controlled Change.
- Keep unknown or conflicting product facts explicit; never promote repository observations, mocks, or inference to product truth.
- Keep UI/UX providers optional. Their absence must not block BP, repository-fact, governance, or handoff work unrelated to a missing design decision.

Read `references/component-contract.md` for component states and load order, `references/output-ownership.md` before writing project artifacts, and `references/maintenance-contract.md` for receipts. Read the remaining references only for publish, upgrade, rollback, baseline/overlay, or structure migration work.

## Directory Lock

The following tree is the `structure_version: 2` package contract. It supersedes the v1 `core/pomaster/` and single-child wrapper layout. Fixed entries may move, appear, or disappear only through the controlled structure migration described in `references/structure-migration.md`.

<!-- DIRECTORY_LOCK:START -->
```text
pomaster/
├─ .gitattributes
├─ SKILL.md
├─ agents/
│  └─ openai.yaml
├─ manifests/
│  └─ components.lock.yaml
├─ adapters/
│  ├─ frontend-hard-spec.md
│  ├─ backend-hard-spec.md
│  ├─ what-bp-should-do.md
│  ├─ what-frontend-coding-should-do.md
│  └─ what-backend-coding-should-do.md
├─ references/
│  ├─ component-contract.md
│  ├─ maintenance-contract.md
│  ├─ output-ownership.md
│  ├─ spec-baseline-and-overlay.md
│  ├─ publish-contract.md
│  ├─ upgrade-and-rollback.md
│  └─ structure-migration.md
├─ scripts/
│  ├─ verify_directory_lock.py
│  ├─ hash_component_tree.py
│  ├─ sync_component.py
│  ├─ governance_sync.py
│  ├─ publish_skill.py
│  ├─ aggregate_maintenance_receipts.py
│  └─ validate_output_ownership.py
├─ tests/
│  ├─ contracts/
│  ├─ integration/
│  └─ fixtures/
└─ components/
   ├─ frontend-hard-spec/
   │  ├─ SKILL.md
   │  ├─ README.md
   │  ├─ scripts/inject.py
   │  └─ assets/universal/
   ├─ backend-hard-spec/
   │  └─ SKILL.md
   ├─ what-bp-should-do/
   │  ├─ original/
   │  │  ├─ SKILL.md
   │  │  ├─ BACKLOG.md
   │  │  └─ references/
   │  └─ external/
   │     └─ log-20260710-02.md
   ├─ what-frontend-coding-should-do/
   │  ├─ SKILL.md
   │  ├─ agents/openai.yaml
   │  ├─ references/
   │  ├─ assets/
   │  │  ├─ frontend-anatomy/
   │  │  └─ frontend-to-backend/
   │  └─ scripts/
   └─ what-backend-coding-should-do/
      └─ SKILL.md
```
<!-- DIRECTORY_LOCK:END -->

## Protect component boundaries

- Treat `components/frontend-hard-spec/**`, `components/what-bp-should-do/original/**`, and `components/what-bp-should-do/external/**` as immutable vendor zones.
- Upgrade immutable zones only through `scripts/sync_component.py`: stage, hash, validate, show a dry-run, explicitly confirm, and replace the whole zone.
- Never patch, format, normalize line endings, or add PoMaster notes inside a vendor zone.
- Put orchestration changes in `adapters/**` or `references/**`, not in the original component.
- Do not let one component write another component's directory or project output root.
- Publish only through `scripts/publish_skill.py`; never edit the published discovery copy directly.

Run `python scripts/hash_component_tree.py <zone>` to inspect a byte-level lock and `python scripts/verify_directory_lock.py --check-sources` when the recorded import sources are available.
