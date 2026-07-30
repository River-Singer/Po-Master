# frontend-hard-spec adapter

Use this adapter for `bootstrap`, `governance-sync`, or the frontend implementation gate.

1. Run `python scripts/verify_directory_lock.py` and stop on any immutable-content drift.
2. Read the complete `components/frontend-hard-spec/SKILL.md` before applying this adapter; this adapter never substitutes for that entry.
3. Preserve the original skill workflow by using the outer `scripts/governance_sync.py` entry. It executes the vendored `scripts/inject.py` against staging, defaults to dry-run, and requires explicit `--confirm` before project writes. Never invoke `inject.py --confirm` directly against an existing project baseline.
4. Limit ownership to the original universal baseline file set under `.trellis/spec/frontend/`. Treat that managed baseline as a read-only project dependency. Never inject project-specific knowledge into the baseline and never overwrite guides, outputs, hooks, or runtime files.
5. The helper records last-installed per-file hashes at `.trellis/spec/frontend/.pomaster-baseline.json`. Before replacing an installed baseline file, it compares last-installed, current project, and incoming hashes. It replaces only when current equals last-installed; otherwise it fails closed and reports all three values.

Run `python scripts/governance_sync.py --project-root <project>` to preview and add `--confirm` only after reviewing the plan. The helper preserves unrelated files in the managed baseline directory and never reads or writes `.trellis/spec/guides/**` or `outputs/**`.

At the implementation gate, read the installed `.trellis/spec/frontend/index.md`, take the union of its default baseline and task-matched semantic IDs, and use the vendored provider's `scripts/inject.py --curate-task <task-dir> --protocol <semantic-id> ...` in dry-run then confirm mode. This delegates to the project's native `.trellis/scripts/task.py add-context` for `implement` and `check`; do not use `spec-manifest.jsonl` as the standard Trellis loading path and do not add hooks.

Record applicable protocol semantic IDs and reasons in the Trellis task. Project-facing knowledge belongs under `.trellis/spec/guides/**` or `outputs/**`; it must never be copied into the managed `.trellis/spec/frontend/*.md` baseline. A reusable cross-project rule is proposed upstream to frontend-hard-spec and reaches projects only through a reviewed governance-sync.

Note on scope: governance-sync operates only over `.trellis/spec/frontend/**` universal baseline files. It never touches `.trellis/spec/guides/**` (thinking guides, project guides, and component-compiled living manuals), `.trellis/spec/pomaster/**` (structure history), `outputs/**`, hooks, or runtime.

## Runtime enforcement (structure v9)

Since structure v8 the installed frontend baseline flows through
`scripts/install_spec_enforcement.py`, which patches the consumer project's
`.claude/hooks/session-start.py` and `.trellis/scripts/task.py`. Structure v9
extends the same path to the backend layer (see
`adapters/backend-hard-spec.md`). In every consumer project that has run
`install_spec_enforcement.py --confirm`, each SessionStart hook emits:

- `<spec-tldr>` — MUST / MUST NOT summary of every installed protocol across
  both `.trellis/spec/frontend/*.md` (`master:*-protocol`) and
  `.trellis/spec/backend/**/*.md` (`backend:*-protocol` /
  `backend-stack:*`). Frontend TL;DR bullets come from the 5-field
  frontmatter `must` / `must_not` lists.
- `<spec-bound>` — the full body of every protocol listed in the active
  task's `task.json.spec_binding.protocols`. Bind frontend IDs with
  `python .trellis/scripts/task.py bind-spec <task> master:<slug>-protocol`.

`bind-spec` accepts three ID prefixes (`master:`, `backend:`,
`backend-stack:`) and rejects any ID that does not resolve to an installed
protocol file once the corresponding spec layer directory exists.
