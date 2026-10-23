# Output ownership

Treat paths in `manifests/components.lock.yaml` as repository-relative roots. Active roots grant write authority; reserved roots only prevent incompatible claims until a placeholder becomes active.

- `frontend-hard-spec`: only the universal protocol files it seeds under
  `.trellis/spec/frontend/` (`index.md` + the flat numbered protocols). That
  directory is a writable project spec directory: the provider refreshes its own
  seeded files and never claims, removes, or rejects project-added spec files in
  it.
- `what-bp-should-do`: `outputs/bp/**` and `.trellis/spec/guides/product/BP-BLUEPRINT.md`.
- `what-frontend-coding-should-do`: `outputs/frontend/**`, `outputs/handoffs/frontend-to-bp/**`, `outputs/handoffs/frontend-to-backend/**`, `.trellis/spec/guides/frontend/FRONTEND-ANATOMY.md`, and `.trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md`. Inside that authority, v3 fixes planned, verified, generated, handoff, and archive lanes; `outputs/frontend-anatomy/**`, `10_working`, `20_delivery`, `outputs/FRONTEND-ANATOMY.md`, and `outputs/frontend/30_generated/FRONTEND-IMPLEMENTATION-BRIEF.md` are migration-only.
- `backend-hard-spec`: only the universal protocol / stack overlay / profile files
  it seeds under `.trellis/spec/backend/**`. That directory is a writable project
  spec directory: the provider seeds missing files only, never overwrites an
  existing protocol (the project edits those in place to hold its own rules), and
  never claims, removes, or rejects project-added spec files in it. Guides, outputs, Trellis
  hooks/runtime, and provider authoring templates are outside its authority.
- `what-backend-coding-should-do`: active roots are exactly
  `outputs/backend/**`, `outputs/handoffs/backend-to-bp/**`,
  `outputs/handoffs/backend-to-frontend/**`,
  `outputs/handoffs/backend-to-test/**`,
  `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md`, and
  `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`. The receiver lane remains
  isolated: lifecycle initialization cannot create or modify it. Inside its
  authority, `outputs/backend/00_input/provider-not-applicable.yaml`
  (`document_type: provider-not-applicable-ledger`) is the project's explicit
  ledger of `backend-hard-spec` files that do not apply: each entry uses the
  retirement-ledger shape (`kind: provider_not_applicable`, reason, actor,
  `last_anchor{path, provider_sha256}`); `governance_sync` neither seeds nor
  reports such a file as pending while its provider bytes are unchanged, and the
  backend authority fingerprint (v2) binds the installed provider files plus this
  ledger instead of the package provider tree.
- Backend migration roots are
  `outputs/backend/30_generated/BACKEND-IMPLEMENTATION-BRIEF.md`,
  `outputs/BACKEND-ANATOMY.md`, and `outputs/backend-anatomy/**`. They permit
  inspection/archive/removal only through the dry-run-first migration
  transaction and are never canonical dual-write targets.
- **Role components (`what-architect-should-do`, `what-tester-should-do`, `what-designer-should-do`, `what-documenter-should-do`)**: **no active write authority** — `active_roots: []` and no `reserved_roots`. Their `components/<role>/skills/` subtrees are read-only sub-skill catalogs. Any sub-skill artifact (test plans, quality reports, docx/pdf/pptx outputs, debug logs, design tokens) belongs to the invoking user's project at project-relative paths chosen by the user or the sub-skill's own contract; role components never claim ownership of those roots. Sub-skill scripts may only execute after main-agent + user explicit confirmation (see `skill-catalog-contract.md`).
- Thinking guides (`.trellis/spec/guides/*.md`), `.trellis/spec/guides/GUIDES-GOVERNANCE.md`, `.trellis/spec/guides/pomaster/**`, and `.trellis/spec/pomaster/**` are maintained exclusively by native `trellis-update-spec`; pomaster component owners never write them. Only exact `.trellis/spec/guides/{product,frontend,backend}/<manual>.md` files declared above are component-owned.
- PoMaster aggregation owns only navigation/index artifacts and task-local aggregate receipts; it does not own domain正文.

## Orchestrator-owned roots

In addition to the navigation/index artifacts above, the `pomaster` orchestrator owns the following repository-relative roots:

- `outputs/archive/` — long-term retention for migrated discussions, old drafts, superseded specifications, and historical snapshots. Files moved here keep their original names and timestamps.
- `outputs/audit/` — validation reports, discussion routing receipts, spec-content-guard reports, and other governance evidence produced by orchestrator scripts.
- `outputs/skill-invocations/` — unified landing zone for role-component sub-skill artifacts. Role components (`what-architect-should-do`, `what-tester-should-do`, `what-designer-should-do`, `what-documenter-should-do`) do not own any `outputs/**` roots themselves, but their invoked sub-skills may write per-call artifacts under `outputs/skill-invocations/<YYYYMMDD-HHMMSS>-<skill-id>/`.

These roots are declared in `manifests/components.lock.yaml` under `orchestrator_ownership.active_roots` and must not overlap with any component-owned active or reserved root.

## `doc/` temporary status

`doc/` is intentionally excluded from all component `active_roots` and is treated as a temporary draft/scratch zone. It has no active owner.

- Files placed in `doc/` must be migrated to a canonical active-root location or archived in `outputs/archive/` within 7 days.
- `doc/README.md` documents this rule.
- `doc/.archive/` is a staging area for unclaimed drafts awaiting canonical routing or deletion.
- Subdirectories not covered by an explicit migration plan (for example, `doc/talkwith lvxin/`) may remain until their ownership is explicitly decided, but they do not acquire implicit ownership by staying in `doc/`.

## Migration rule from `doc/` to `outputs/archive/`

When a discussion log, old draft, or historical snapshot is moved from `doc/` to `outputs/archive/`:

1. Preserve the original filename and any embedded timestamp (for example, `log-20260731.md` stays `log-20260731.md`).
2. Preserve the original file modification timestamp where possible.
3. Route the file to the appropriate subdirectory: `outputs/archive/discussions/` for logs and discussion notes, `outputs/archive/promotion-YYYYMMMDD/` for promotional material, or another purpose-named subdirectory for old specification snapshots.
4. Do not extract and copy raw log content into spec or component outputs. If a log contains actionable governance conclusions, the owning component must re-derive them in its own canonical location and language.

## Lane minimum-output rules

### `what-frontend-coding-should-do`

- `prepare` stage: `outputs/frontend/10_planned/` must not be empty at the end of the stage. It must contain at least the planned slice relevant to the current task (for example, screen registry, component demand, API requirement registry, or predevelopment confirmation).
- `maintain` stage: after the first implementation and every subsequent frontend change, update `outputs/frontend/20_verified/` and synchronize the `outputs/handoffs/frontend-to-backend/` lane with the current API contract and anatomy facts.
- Generated briefs: `outputs/frontend/30_generated/` may contain implementation briefs, but generated Markdown must never masquerade as a compiler source or verified code fact.
- Handoffs: `outputs/handoffs/frontend-to-bp/` and `outputs/handoffs/frontend-to-backend/` must remain current with the task scope and receipted at closeout.

### Role-component sub-skill artifacts

Role components have no active `outputs/**` roots. When a sub-skill is invoked, its artifacts must land under `outputs/skill-invocations/<YYYYMMDD-HHMMSS>-<skill-id>/`. The orchestrator does not own the content semantics of these artifacts; it only owns the directory structure, freshness envelope and routing convention.

## Output ownership overlaps

Reject equal or ancestor/descendant overlaps between different active writers, and reject an active root that intrudes into another component's reserved root. Directional handoffs reference a stable `CONTRACT-ID` and one authoritative owner; PoMaster must not generate a third contract body.

Every living manual requires an exact per-file `active_roots` claim. Owning a
parent guides directory, or having no exact claim, is invalid even when the
frontmatter's `owner` text looks plausible.
