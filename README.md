# Po-Master

[Po-Master](https://github.com/River-Singer/Po-Master) is a Codex/Trellis skill package for orchestrating enterprise product delivery from business blueprint intake to frontend implementation governance, backend handoff, and delivery closeout.

It is not a frontend framework, a backend framework, or a replacement for Trellis. Po-Master is an orchestration layer: it keeps business truth, frontend delivery evidence, backend contract responses, and task closeout receipts in separate accountable lanes.

## What Po-Master does

Po-Master coordinates nine fixed components - five core plus four role components that hold SOP-node-scoped sub-skill catalogs without owning any `outputs/**` roots:

| Component | Status | Responsibility |
| --- | --- | --- |
| `what-bp-should-do` | vendored | Normalize interviews, notes, policies, drafts, and samples into a traceable business blueprint. |
| `frontend-hard-spec` | vendored | Install universal frontend engineering protocols into Trellis specs. |
| `what-frontend-coding-should-do` | active | Prepare frontend delivery plans, maintain post-development anatomy, scan implementation evidence, and coordinate backend handoffs. |
| `what-backend-coding-should-do` | active | Prepare, maintain, and close out backend implementation guides while preserving isolated frontend-contract receiver mode. |
| `backend-hard-spec` | vendored | Install and verify the managed universal backend baseline from the locked 71-file provider publication. |
| `what-architect-should-do` | role | Architecture selection, repository-structure review, and technical assessment (SOP nodes N0+N3); mounts `check-project-structure`. |
| `what-tester-should-do` | role | Quality gates, test planning, and debug SOP (SOP nodes N5+X-DBG); mounts `quality-architecture-gate`, `replay-against-spec`, and `debug-mode`. |
| `what-designer-should-do` | role (skeleton) | Visual design and handoff (SOP node N2); PR-1 skeleton, `skills/` empty. |
| `what-documenter-should-do` | role (skeleton) | Documentation and deliverables (SOP node N7); PR-1 skeleton, `skills/` empty. |

The package is intentionally strict about ownership:

- BP owns business truth.
- Frontend owns technical derivation, implementation evidence, UI/content truth, and frontend anatomy.
- Backend uses five separate authority layers: BP business facts; `.trellis/spec/backend/**` universal baseline; `.trellis/spec/backend-project/**` project conventions; `outputs/backend/**` plus handoffs for machine evidence; and two compiler-owned backend living manuals.
- Backend/API owners confirm or reject frontend contract baselines through explicit receiver responses that remain isolated from backend lifecycle initialization.
- Trellis remains the task workflow authority.

## Repository layout

```text
pomaster/
├── SKILL.md
├── requirements.txt
├── agents/
├── adapters/
├── components/
├── manifests/
│   └── components.lock.yaml
├── references/
├── scripts/
└── tests/
```

Key scripts:

- `scripts/pomaster.py` — unified dry-run-first prepare/maintain/closeout/status/recover entrypoint.
- `scripts/governance_sync.py` — dry-run-first frontend/backend baseline installation with three-way drift protection.
- `scripts/install_spec_enforcement.py` — installs spec-enforcement patches (SessionStart `<spec-tldr>`/`<spec-bound>` + `task.py bind-spec`) into a consumer project for the frontend and backend hard-spec.
- `scripts/verify_directory_lock.py` — validates the controlled package structure and component locks.
- `scripts/validate_output_ownership.py` — prevents components from writing outside their declared output roots.
- `scripts/audit_spec_intrusion.py` — audits `.trellis/spec/**` for AI-injected non-spec content.
- `scripts/publish_skill.py` — publishes the authoritative package into `.agents/skills/pomaster`.
- `scripts/sync_component.py` — stages, diffs, and transactionally replaces a locked vendored component zone.
- `scripts/hash_component_tree.py` — computes byte-exact per-file and tree SHA-256 locks for a component zone.
- `scripts/aggregate_maintenance_receipts.py` — validates and aggregates the five component maintenance receipts.
- `scripts/router.py` — intent router recommending SOP nodes and skills from the SKILL catalog; never auto-invokes.
- `scripts/pomaster_transaction.py` — durable project-local transaction support for PoMaster-owned outputs.

## Delivery truth gates

Po-Master includes delivery gates that fail closed when evidence is ambiguous or stale:

- explicit action-to-acceptance bindings for frontend delivery coverage;
- UI content truth scanning from TSX/JSX source evidence;
- fail-closed handling for custom components and non-approved external render dependencies;
- frontend anatomy source digest checks;
- current-state recomputation before closeout.

These gates are designed to stop a handoff from looking complete when the database, API, UI behavior, or evidence chain is still under-specified.

## Backend governance

The backend provider publication is byte-locked to `README.md`, `SKILL.md`,
`assets/**`, and `scripts/inject.py`. Its consumer runtime set is narrower:
only `assets/universal/** + assets/stacks/**` is installed under
`.trellis/spec/backend/**`. Provider templates, project overlays, guides,
outputs, Trellis hooks, and runtime are outside that transaction.

Preview governance installation first. A pre-existing
`.trellis/spec/backend/**` tree without trusted `.pomaster-baseline.json` state
is a migration blocker; classify project rules into
`.trellis/spec/backend-project/**` and project/task facts into outputs before
confirmation. Never confirm the provider injector directly against a
PoMaster-managed project.

The backend lifecycle compiles exactly:

- `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md` from backend input/planned sources;
- `.trellis/spec/guides/backend/BACKEND-ANATOMY.md` from complete verified sources, original evidence, and a matching verified receipt.

Frontend-proposal review remains receiver-only and writes only
`outputs/handoffs/backend-to-frontend/**`.

## Installation for local development

Use Python 3.11+ and install the pinned runtime dependencies:

```bash
python -m pip install -r requirements.txt
```

On Windows inside Codex Desktop, the bundled Python runtime can also be used if available.

## Validation

Run the package checks from the repository root:

```bash
python scripts/verify_directory_lock.py
python scripts/verify_directory_lock.py --check-sources
python scripts/validate_output_ownership.py
python -m unittest discover -s tests -v
python scripts/publish_skill.py --verify-only
```

Expected behavior:

- directory and ownership checks return `ok: true`;
- tests pass, with platform-specific skips allowed where Windows symlink/junction privileges are unavailable;
- publish verification reports identical source and destination tree hashes after `publish_skill.py --confirm`.

## Publishing into a Codex/Trellis workspace

The authoritative source is this `pomaster/` package. The generated discovery copy lives at:

```text
.agents/skills/pomaster/
```

Publish with:

```bash
python scripts/publish_skill.py --confirm
python scripts/publish_skill.py --verify-only
```

Do not edit `.agents/skills/pomaster/` directly.

## Using the skill

In a Trellis-managed project, invoke Po-Master when a task touches product delivery knowledge, BP materials, frontend planning/implementation/maintenance, frontend-hard-spec governance, or frontend-to-backend handoff contracts.

Typical closeout flow:

```text
$pomaster maintain
→ aggregate component receipts
→ trellis-update-spec
→ Trellis Phase 3.4 commit
→ trellis-finish-work
```

For structure-v7 rollback, recover any active transaction first, preserve the
receiver lane byte-for-byte, restore legacy backend guides only from the
verified migration archive, and restore the structure-v6 package
manifest/tree/provider placeholder as one package revision. See
`references/upgrade-and-rollback.md`.

## Design note

Po-Master treats FSD, BFF, REST, and GraphQL as concepts from different architectural layers. It does not assume every frontend project should use “FSD + logical BFF + REST/GraphQL hybrid evolution.” Instead, it asks the project to declare its actual architecture and then verifies delivery evidence against that declared boundary.
