# what-backend-coding-should-do adapter

Load the complete component and choose exactly one mode.

Lifecycle mode owns `outputs/backend/**`,
`outputs/handoffs/backend-to-bp/**`, `outputs/handoffs/backend-to-test/**`,
and the two exact guide files:

- `prepare`: initialize/validate editable backend sources and compile
  `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md`. Only missing
  templates are created; an existing source whose content differs from its
  template is the project's filled-in fact and is preserved, never a conflict.
  The `backend-hard-spec` provider is planned as a dry-run and applied only
  after every validation of the prepare plan has passed (a failed prepare
  leaves no provider writes);
- `maintain`: require complete verified sources and five typed original
  evidence classes; bind each immutable event to its task/review/revision/BP
  scope plus a timezone-aware snapshot `验证时间` before compiling
  `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`;
- `closeout`: byte-check both guides, evidence digests, lifecycle state, and
  maintenance receipt.

The latest receipt is a compatibility projection. Preserve immutable events
under `outputs/backend/20_verified/receipts/events/**` and their typed immutable
receipts under `outputs/backend/20_verified/maintenance-events/**`.
An unchanged authority/facts/artifact bundle may advance provenance across
tasks; authority changes require explicit `rebind`, untrusted legacy state
requires explicit `takeover`, and content/evidence/CAS conflicts fail closed.

Canonical guides are deterministic and read-only. The old Brief/Anatomy roots
are migration-only; `migrate_backend_guides.py` is dry-run-first and may
archive verified legacy bytes only in one rollback-safe confirmed transaction.
Do not dual-write canonical and legacy paths.

Receiver-only mode preserves the original contract exactly. Input is the
persisted frontend proposal plus backend-owned response source, bound to
proposal ID/version/semantic hash, exact artifact hash, candidate OpenAPI hash,
accountable owner/scope, and trusted receipts. Write only
`outputs/handoffs/backend-to-frontend/**`; never initialize backend lifecycle
outputs or compile guides. Keep architecture dimensions independent.

In both modes, read but never rewrite BP truth, frontend proposal bytes,
`.trellis/spec/backend/**`, non-backend guides, another component's outputs, or
Trellis runtime. Return `load_state: loaded` and the normal maintenance
decision.

## Future hook: effective_code (not implemented in stage 1)

When a future structure migration activates a backend anatomy compiler
(parent to `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`), its
maintenance receipt schema MUST include `effective_code: { statements,
source, tool }` mirroring the frontend contract. No implementation is
part of stage 1 -- this line is a forward-looking commitment so consumers
of the receipt schema know the shape ahead of time.

## audit-spec-intrusion action (stage 1)

Before `maintain` or `closeout` returns, `what-backend-coding-should-do` MUST run
`python pomaster/scripts/audit_spec_intrusion.py --project-root <root>
--component-owner what-backend` and evaluate the exit code:

- exit 0: proceed to closeout.
- exit 1 (warnings): report warnings to main agent; closeout proceeds only
  after main agent explicit acknowledgement.
- exit 2 (hard-fail): closeout BLOCKED. Component owner must remove offending
  content from `.trellis/spec/**` (see GUIDES-GOVERNANCE.md §3 forbidden list)
  and re-run before closeout can proceed.

The audit scans `.trellis/spec/backend/**` and `.trellis/spec/guides/backend/**`
per this component's authority scope. Until the future backend anatomy
compiler activates (stage 2/3), this audit primarily protects the
`spec/backend` universal baseline from being edited by mistake; once the
compiler ships, the audit continues to gate the compiler-owned guide
directory. Detection patterns are hard-coded per GUIDES-GOVERNANCE.md §3;
extending them requires code + structure migration.
