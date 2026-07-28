# Output ownership

Treat paths in `manifests/components.lock.yaml` as repository-relative roots. Active roots grant write authority; reserved roots only prevent incompatible claims until a placeholder becomes active.

- `frontend-hard-spec`: only its installed universal baseline file set under `.trellis/spec/frontend/`.
- `what-bp-should-do`: `outputs/bp/**`.
- `what-frontend-coding-should-do`: `outputs/frontend/**`, `outputs/FRONTEND-ANATOMY.md`, `outputs/handoffs/frontend-to-bp/**`, and `outputs/handoffs/frontend-to-backend/**`. Inside that authority, v3 fixes planned, verified, generated, handoff, and archive lanes; `outputs/frontend-anatomy/**`, `10_working`, and `20_delivery` are migration-only.
- `what-backend-coding-should-do`: only `outputs/handoffs/backend-to-frontend/**`, for receiver-owned proposal intake/review responses and receipts. It may read but never modify frontend proposal or BP roots.
- `backend-hard-spec` remains a placeholder. Backend baseline governance, backend anatomy, `outputs/BACKEND-ANATOMY.md`, and `outputs/backend-anatomy/**` remain reserved without active write authority.
- **Role components (`what-architect-should-do`, `what-tester-should-do`, `what-designer-should-do`, `what-documenter-should-do`)**: **no active write authority** — `active_roots: []` and no `reserved_roots`. Their `components/<role>/skills/` subtrees are read-only sub-skill catalogs. Any sub-skill artifact (test plans, quality reports, docx/pdf/pptx outputs, debug logs, design tokens) belongs to the invoking user's project at project-relative paths chosen by the user or the sub-skill's own contract; role components never claim ownership of those roots. Sub-skill scripts may only execute after main-agent + user explicit confirmation (see `skill-catalog-contract.md`).
- PoMaster aggregation owns only navigation/index artifacts and task-local aggregate receipts; it does not own domain正文.

Reject equal or ancestor/descendant overlaps between different active writers, and reject an active root that intrudes into another component's reserved root. Directional handoffs reference a stable `CONTRACT-ID` and one authoritative owner; PoMaster must not generate a third contract body.
