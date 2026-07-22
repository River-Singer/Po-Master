# Frontend writer output-path policy

All component writers receive repository-relative paths. Absolute paths, `..`, forbidden roots, paths outside the component's active roots, and symlink/junction escapes are rejected before staging or writing. Migration rejects every symlink or junction in the legacy `outputs` tree. File compilers also reject linked output nodes even when the resolved target would remain inside the same component-owned tree.

`scripts/output_path_policy.py` is the reusable policy module. A writer should pass the narrowest allowed root it owns.

The v3 lanes are fixed:

- BP-bound input: `outputs/frontend/00_input/**`.
- Pre-development planned source: `outputs/frontend/10_planned/**`.
- Post-development verified source and receipts: `outputs/frontend/20_verified/**`.
- Deterministic pre-development view: `outputs/frontend/30_generated/FRONTEND-IMPLEMENTATION-BRIEF.md`.
- Backend handoff source: `outputs/handoffs/frontend-to-backend/source/**`.
- Backend handoff contract: exactly `outputs/handoffs/frontend-to-backend/contract.yaml`.
- Backend handoff Markdown: exactly `outputs/handoffs/frontend-to-backend/FRONTEND-TO-BACKEND.md`.
- Backend handoff receipts: exactly `outputs/handoffs/frontend-to-backend/sync-receipts/<task-id>.yaml`; no compiled target may overlap `source/**`.
- Final compiled code anatomy: exactly `outputs/FRONTEND-ANATOMY.md`.
- v2 archive: `outputs/frontend/90_archive/v2/**`; legacy tools may write there only through the migration command.

Repository scanning must target `20_verified` and may never mutate `10_planned`. A generated Markdown file is never an input to another compiler. Legacy `10_working`, `20_delivery`, and `outputs/frontend-anatomy` are read only during an explicit migration.
