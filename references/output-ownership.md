# Output ownership

Treat paths in `manifests/components.lock.yaml` as repository-relative roots. Active roots grant write authority; reserved roots only prevent incompatible claims until a placeholder becomes active.

- `frontend-hard-spec`: only its installed universal baseline file set under `.trellis/spec/frontend/`.
- `what-bp-should-do`: `outputs/bp/**`.
- `what-frontend-coding-should-do`: `outputs/FRONTEND-ANATOMY.md`, `outputs/frontend-anatomy/**`, and `outputs/handoffs/frontend-to-backend/**` when activated.
- Backend placeholders: future backend baseline, anatomy, and backend-to-frontend roots are reserved without active write authority.
- PoMaster aggregation owns only navigation/index artifacts and task-local aggregate receipts; it does not own domain正文.

Reject equal or ancestor/descendant overlaps between different active writers, and reject an active root that intrudes into another component's reserved root. Directional handoffs reference a stable `CONTRACT-ID` and one authoritative owner; PoMaster must not generate a third contract body.
