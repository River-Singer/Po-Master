# Po-Master

[Po-Master](https://github.com/River-Singer/Po-Master) is a Codex/Trellis skill package for orchestrating enterprise product delivery from business blueprint intake to frontend implementation governance, backend handoff, and delivery closeout.

It is not a frontend framework, a backend framework, or a replacement for Trellis. Po-Master is an orchestration layer: it keeps business truth, frontend delivery evidence, backend contract responses, and task closeout receipts in separate accountable lanes.

## What Po-Master does

Po-Master coordinates five fixed components:

| Component | Status | Responsibility |
| --- | --- | --- |
| `what-bp-should-do` | vendored | Normalize interviews, notes, policies, drafts, and samples into a traceable business blueprint. |
| `frontend-hard-spec` | vendored | Install universal frontend engineering protocols into Trellis specs. |
| `what-frontend-coding-should-do` | active | Prepare frontend delivery plans, maintain post-development anatomy, scan implementation evidence, and coordinate backend handoffs. |
| `what-backend-coding-should-do` | active receiver | Review frontend-to-backend contract proposals and record accountable backend responses. |
| `backend-hard-spec` | placeholder | Reserved for a future backend hard-spec component; intentionally inactive today. |

The package is intentionally strict about ownership:

- BP owns business truth.
- Frontend owns technical derivation, implementation evidence, UI/content truth, and frontend anatomy.
- Backend/API owners confirm or reject contract baselines through explicit receiver responses.
- Trellis remains the task workflow authority.

## Repository layout

```text
pomaster/
├── SKILL.md
├── requirements.txt
├── adapters/
├── components/
├── manifests/
│   └── components.lock.yaml
├── references/
├── scripts/
└── tests/
```

Key scripts:

- `scripts/pomaster.py` — root orchestration CLI for prepare, maintain, closeout, and current-state checks.
- `scripts/verify_directory_lock.py` — validates the controlled package structure and component locks.
- `scripts/validate_output_ownership.py` — prevents components from writing outside their declared output roots.
- `scripts/publish_skill.py` — publishes the authoritative package into `.agents/skills/pomaster`.

## Delivery truth gates

Po-Master includes delivery gates that fail closed when evidence is ambiguous or stale:

- explicit action-to-acceptance bindings for frontend delivery coverage;
- UI content truth scanning from TSX/JSX source evidence;
- fail-closed handling for custom components and non-approved external render dependencies;
- frontend anatomy source digest checks;
- current-state recomputation before closeout.

These gates are designed to stop a handoff from looking complete when the database, API, UI behavior, or evidence chain is still under-specified.

## Installation for local development

Use Python 3.11+ and install the pinned runtime dependencies:

```bash
python -m pip install -r requirements.txt
```

On Windows inside Codex Desktop, the bundled Python runtime can also be used if available.

## Validation

Run the package checks from the repository root:

```bash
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

## Design note

Po-Master treats FSD, BFF, REST, and GraphQL as concepts from different architectural layers. It does not assume every frontend project should use “FSD + logical BFF + REST/GraphQL hybrid evolution.” Instead, it asks the project to declare its actual architecture and then verifies delivery evidence against that declared boundary.

