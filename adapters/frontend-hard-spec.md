# frontend-hard-spec adapter

Use this adapter for `bootstrap`, spec seeding, or the frontend implementation gate.

1. Run `python scripts/verify_directory_lock.py` and stop on any provider-side vendored-zone drift.
2. Read the complete `components/frontend-hard-spec/SKILL.md` before applying this adapter; this adapter never substitutes for that entry.
3. Preserve the original skill workflow by using the outer `scripts/governance_sync.py` entry. It executes the vendored `scripts/inject.py` against staging, defaults to dry-run, and requires explicit `--confirm` before project writes.
4. Limit provider ownership to the universal protocol files it seeds under `.trellis/spec/frontend/` (`index.md` + the flat numbered protocols). That directory is a **writable project spec directory**: the project may add its own spec files there, and the provider must never remove, overwrite, or reject them. Never write guides, outputs, hooks, or runtime files.
5. Seeding is non-destructive: it fills only missing protocol files, never overwrites an existing one, and preserves every project-added file byte-for-byte. There is no provider lock, no last-installed state, and no drift block. `--refresh-protocols` opts into overwriting.

Run `python scripts/governance_sync.py --project-root <project>` to preview and add `--confirm` only after reviewing the plan. The helper reports `preserved_project_files` and never reads or writes `.trellis/spec/guides/**` or `outputs/**`.

At the implementation gate, read the installed `.trellis/spec/frontend/index.md`, take the union of its default baseline and task-matched semantic IDs, and use the vendored provider's `scripts/inject.py --curate-task <task-dir> --protocol <semantic-id> ...` in dry-run then confirm mode. This delegates to the project's native `.trellis/scripts/task.py add-context` for `implement` and `check`; do not use `spec-manifest.jsonl` as the standard Trellis loading path and do not add hooks.

Record applicable protocol semantic IDs and reasons in the Trellis task.

**Project-specific rules MUST be written into the matching numbered protocol file inside `.trellis/spec/frontend/`, and a new file MUST NOT be created for them.** Use the topic-to-protocol routing table in `index.md` to pick the target (state management -> 18, money -> 13, permissions -> 17, forms -> 28, ...). Creating a parallel `*-project.md` / `project-conventions.md` file splits the spec into two surfaces and the task-injection matrix will never load it. Only when a rule has no owning topic among the existing protocols may a new file be added, and then `index.md` must be updated in the same change to keep the bidirectional index intact.

In-place editing is safe: seeding fills only genuinely missing protocol files and never overwrites an existing one, so project rules survive. `--verify-installed` reports edited protocols as `project_edited_files` rather than failing. Only an explicit `--refresh-protocols` restores provider bytes (discarding those edits). A reusable cross-project rule is additionally proposed upstream to frontend-hard-spec so other projects get it through a reviewed provider release.

Note on scope: the re-seed path operates only over the provider's own protocol files under `.trellis/spec/frontend/`. It never touches `.trellis/spec/guides/**` (thinking guides, project guides, and component-compiled living manuals), `.trellis/spec/pomaster/**` (structure history), `outputs/**`, hooks, or runtime.

## Runtime enforcement

The seeded frontend protocols flow through `scripts/install_spec_enforcement.py`,
which patches the consumer project's `.claude/hooks/session-start.py` and
`.trellis/scripts/task.py`. The same path covers the backend layer (see
`adapters/backend-hard-spec.md`). In every consumer project that has run
`install_spec_enforcement.py --confirm`, each SessionStart hook emits:

- `<spec-tldr>` — MUST / MUST NOT summary of every seeded protocol across
  both `.trellis/spec/frontend/*.md` (`master:*-protocol`) and
  `.trellis/spec/backend/**/*.md` (`backend:*-protocol` /
  `backend-stack:*`). Frontend bullets and priority are parsed from the flat
  no-frontmatter body (`## Scope` for priority, `## MUST` / `## MUST NOT` for
  bullets).
- `<spec-bound>` — the full body of every protocol listed in the active
  task's `task.json.spec_binding.protocols`. Bind frontend IDs with
  `python .trellis/scripts/task.py bind-spec <task> master:<slug>-protocol`.

`bind-spec` accepts three ID prefixes (`master:`, `backend:`,
`backend-stack:`) and rejects any ID that does not resolve to a seeded
protocol file once the corresponding spec layer directory exists.

## Injector machine contract

`scripts/inject.py`:

- writes every file via `_atomic_write` (tempfile + fsync + os.replace) and
  rolls back to pre-existing bytes on any failure;
- exposes `--verify-installed` as a read-only mode that checks the provider's
  protocol files are present, reporting in-place edits as `project_edited_files`
  and project-added files as `project_files` without failing on either;
- refuses symlinks / reparse points on the project root, install target,
  and every walked child;
- emits `--curate-task` reason strings carrying full integrity
  (`frontend-hard-spec id=... source=... bytes=... sha256=...
  provider_sha256=...`) so a curated entry is provably byte-exact to the
  provider snapshot that seeded it;
- writes pure JSON to stdout (human-readable progress on stderr), so it is
  subprocess-friendly;
- writes no `.provider-lock.json`, and removes a stale one left by a
  pre-migration install.

Use `python scripts/governance_sync.py --project-root <project>` to preview
and `--confirm` to apply. To verify already-seeded protocol files without
writing, run the vendored
`components/frontend-hard-spec/scripts/inject.py --project-root <project>
--verify-installed`.
