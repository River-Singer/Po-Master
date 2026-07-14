# frontend-hard-spec adapter

Use this adapter only for `bootstrap` or `governance-sync` of the frontend baseline.

1. Run `python scripts/verify_directory_lock.py` and stop on any immutable-content drift.
2. Read the complete `components/frontend-hard-spec/SKILL.md` before applying this adapter; this adapter never substitutes for that entry.
3. Preserve the original skill workflow by using the outer `scripts/governance_sync.py` entry. It executes the vendored `scripts/inject.py` against staging, defaults to dry-run, and requires explicit `--confirm` before project writes. Never invoke `inject.py --confirm` directly against an existing project baseline.
4. Limit ownership to the original universal baseline file set under `.trellis/spec/frontend/`. Never inject `master` and never overwrite `.trellis/spec/frontend-project/**`.
5. The helper records last-installed per-file hashes at `.trellis/spec/frontend/.pomaster-baseline.json`. Before replacing an installed baseline file, it compares last-installed, current project, and incoming hashes. It replaces only when current equals last-installed; otherwise it fails closed and reports all three values.

Run `python scripts/governance_sync.py --project-root <project>` to preview and add `--confirm` only after reviewing the plan. The helper preserves unrelated files in the baseline directory and never reads or writes `.trellis/spec/frontend-project/**`.

Record applicable protocol semantic IDs in the Trellis task. Daily project learning belongs to native `trellis-update-spec`, not this adapter.
