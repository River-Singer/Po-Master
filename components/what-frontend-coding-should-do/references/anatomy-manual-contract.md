# Frontend Anatomy v3 contract

`.trellis/spec/guides/frontend/FRONTEND-ANATOMY.md` is a deterministic, single-file, self-contained frontend product operation and code dissection manual. It is compiled only after real implementation exists and same-scope verification succeeds. It is never a fact source or direct edit target.

## Source boundary

The compiler may read:

- the authoritative BP baseline/delta receipts under `00_input`;
- the current frontend plan under `10_planned` for intent and unresolved work;
- verified code/API/test/runtime sidecars under `20_verified` for current implementation;
- the machine backend contract for current dependency state.

It must never read a generated Markdown view, chat memory, unreviewed scan output as verified truth, frontend-hard-spec正文, or absolute workstation paths. No code or insufficient evidence means no formal Anatomy write.

## Required manual meaning

In a stable order, the manual explains:

1. snapshot, scope, repository revision, review range, authority, and evidence freshness;
2. product purpose, actors, goals, business objects, and essential vocabulary;
3. end-to-end user operations, success outcomes, and recovery paths;
4. pages, entry points, navigation, modes, and information architecture;
5. business/request/edit/permission states, visibility, dangerous actions, errors, and recovery;
6. actual state/data flow and runtime/build entry points;
7. backend capabilities and the contract state actually consumed by Frontend;
8. exact project-relative files, stable symbols, API/schema coordinates, tests, and commands;
9. BP-to-code and code-to-impact traceability;
10. verification and acceptance paths;
11. planned-but-unimplemented work, drift, risks, exceptions, and blockers;
12. engineering decisions needed to understand the current implementation;
13. how to locate, change, verify, and safely hand over each maintained module.

Use Chinese for human-readable prose. Preserve machine IDs, enums, paths, symbols, commands, versions, digests, and markers. Current paths are descriptive coordinates, not directory conventions.

## Integrity

The document records the canonical source digest, body hash, blueprint hash, task/review scope, and repository revision. Ordering, anchors, UTF-8, and LF are fixed. Identical sources produce identical bytes and mtime; generation failure preserves the previous valid manual.

Reject direct edits, source-digest mismatch, missing required evidence classes, generated-Markdown input, normative engineering prose, secrets, and machine-absolute paths.

## Legacy migration

v1/v2 outputs are migration-only. Archive their sources under `outputs/frontend/90_archive/v2/**`. Planned-only legacy Anatomy becomes stale and cannot remain the formal manual. Legacy VERIFIED evidence remains an untrusted migration candidate and must never be transformed directly into v3 verified sidecars. Fresh v3 scan, explicit reconcile evidence, and maintain are required before recompilation; never maintain old and new pipelines in parallel.

## Frontmatter block (stage 1)

The compiled manual opens with a YAML frontmatter block: `id: guide:frontend:anatomy`, `owner: what-frontend-coding-should-do`, `authority: canonical`, `status` in {planned, verified, drift, blocked}. `--check` mode fails closed if the frontmatter is missing, if `owner` diverges from the manifest active_roots for this file, or if the `status`/`authority` value is outside the allowed set. The frontmatter is followed by the existing `POMASTER-GENERATED`, `Source-Digest`, and `Body-SHA256` headers, then the manual body.

## Effective-code metric boundary

The Anatomy body does not carry the `effective_code` block; that field belongs on the frontend maintenance receipt (see `maintenance-validation.md` and `pomaster/references/maintenance-contract.md`). Anatomy is a deterministic operating manual, not a runtime measurement surface.
