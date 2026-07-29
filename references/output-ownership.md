# Output ownership

Treat paths in `manifests/components.lock.yaml` as repository-relative roots. Active roots grant write authority; reserved roots only prevent incompatible claims until a placeholder becomes active.

- `frontend-hard-spec`: only its installed universal baseline file set under `.trellis/spec/frontend/`, including the elaboration subdirectory `.trellis/spec/frontend/meta/**` (authority-and-priority, lifecycle, dev-checklist, global-prohibitions).
- `what-bp-should-do`: `outputs/bp/**` and `.trellis/spec/guides/product/BP-BLUEPRINT.md`.
- `what-frontend-coding-should-do`: `outputs/frontend/**`, `outputs/handoffs/frontend-to-bp/**`, `outputs/handoffs/frontend-to-backend/**`, `.trellis/spec/guides/frontend/FRONTEND-ANATOMY.md`, and `.trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md`. Inside that authority, v3 fixes planned, verified, generated, handoff, and archive lanes; `outputs/frontend-anatomy/**`, `10_working`, `20_delivery`, `outputs/FRONTEND-ANATOMY.md`, and `outputs/frontend/30_generated/FRONTEND-IMPLEMENTATION-BRIEF.md` are migration-only.
- `backend-hard-spec`: only the provider-managed file set under
  `.trellis/spec/backend/**`. `.trellis/spec/backend-project/**`, guides,
  outputs, Trellis hooks/runtime, and provider authoring templates are outside
  its authority.
- `what-backend-coding-should-do`: active roots are exactly
  `outputs/backend/**`, `outputs/handoffs/backend-to-bp/**`,
  `outputs/handoffs/backend-to-frontend/**`,
  `outputs/handoffs/backend-to-test/**`,
  `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md`, and
  `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`. The receiver lane remains
  isolated: lifecycle initialization cannot create or modify it.
- Backend migration roots are
  `outputs/backend/30_generated/BACKEND-IMPLEMENTATION-BRIEF.md`,
  `outputs/BACKEND-ANATOMY.md`, and `outputs/backend-anatomy/**`. They permit
  inspection/archive/removal only through the dry-run-first migration
  transaction and are never canonical dual-write targets.
- **Role components (`what-architect-should-do`, `what-tester-should-do`, `what-designer-should-do`, `what-documenter-should-do`)**: **no active write authority** — `active_roots: []` and no `reserved_roots`. Their `components/<role>/skills/` subtrees are read-only sub-skill catalogs. Any sub-skill artifact (test plans, quality reports, docx/pdf/pptx outputs, debug logs, design tokens) belongs to the invoking user's project at project-relative paths chosen by the user or the sub-skill's own contract; role components never claim ownership of those roots. Sub-skill scripts may only execute after main-agent + user explicit confirmation (see `skill-catalog-contract.md`).
- Thinking guides (`.trellis/spec/guides/*.md`), `.trellis/spec/guides/GUIDES-GOVERNANCE.md`, and `.trellis/spec/pomaster/**` are maintained exclusively by native `trellis-update-spec`; pomaster component owners never write them. Only `.trellis/spec/guides/{product,frontend,backend}/` subdirectories are component-owned per the per-file authority above.
- PoMaster aggregation owns only navigation/index artifacts and task-local aggregate receipts; it does not own domain正文.

Reject equal or ancestor/descendant overlaps between different active writers, and reject an active root that intrudes into another component's reserved root. Directional handoffs reference a stable `CONTRACT-ID` and one authoritative owner; PoMaster must not generate a third contract body.

Every living manual requires an exact per-file `active_roots` claim. Owning a
parent guides directory, or having no exact claim, is invalid even when the
frontmatter's `owner` text looks plausible.
