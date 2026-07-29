# what-backend-coding-should-do adapter

Load this component only for backend contract intake and accountable response.
Apply the original receiver workflow without widening it:

- Input is the exact persisted frontend proposal plus backend-owned response
  source; the binding includes proposal ID, version, semantic hash, artifact
  hash, and candidate OpenAPI hash.
- Outcomes are intake, in-review, needs-change, rejected, confirmed, baseline,
  or changed. Maintenance receipt decisions remain the separate PoMaster set:
  changed, already_current, no_relevant_impact, or blocked.
- Write only `outputs/handoffs/backend-to-frontend/**`; read but never modify
  `frontend-to-backend` and never rewrite BP truth.
- `.trellis/spec/guides/backend/BACKEND-ANATOMY.md` remains reserved until a future structure migration activates it; do not write it. Do not write `.trellis/spec/**`, task-local evidence outside `outputs/handoffs/backend-to-frontend/**`, or another component directory.
- Keep architecture dimensions independent. A boundary/ADR decision cannot
  silently approve unrelated transport, deployment, state, or repository
  decisions.

Return `load_state: loaded`. Do not plan backend code, scan backend source,
generate database migrations, claim post-development verification, write
Backend Anatomy, or activate `backend-hard-spec`.
