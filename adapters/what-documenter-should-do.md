# what-documenter-should-do adapter

Use for post-development documentation and artifact generation: Office document (docx/pdf/pptx/xlsx) CRUD, release notes, internal communications, GIF/motion assets, and web artifact bundling.

1. Read the complete `components/what-documenter-should-do/SKILL.md` before applying this adapter.
2. Route via `scripts/router.py`: when an intent maps to this role, main agent reads the role SKILL.md first, then opens a specific sub-skill's `SKILL.md` (Chinese-native under `components/<role>/skills/<skill-id>/`).
3. **Own no `outputs/**` write authority**. `active_roots: []` and no `reserved_roots`. Sub-skill invocations write their `report.md` + `summary.html` (per `references/skill-catalog-contract.md`) to `outputs/skill-invocations/<t>-<skill-id>/`, which is an orchestrator-owned root, not this component's root. Generated docx/pdf/pptx/xlsx artifacts live under `artifacts/` inside that invocation directory.
4. **Do not write `.trellis/spec/frontend/**`, `.trellis/spec/frontend-project/**`, `.trellis/spec/guides/**`, `.trellis/spec/pomaster/**`, backend-to-frontend response content, or another component's directory** — copywriting and file-format conventions belong to `frontend-hard-spec` 32-file-import-export-protocol and 39-copywriting-protocol. Native `trellis-update-spec` owns project code-spec review and the top-level thinking guides. Sub-skill invocations should write to `outputs/skill-invocations/<t>-<skill-id>/` per `skill-catalog-contract.md`.
5. Do not overlap with `what-frontend-coding-should-do (maintain)`'s `FRONTEND-ANATOMY.md`: Anatomy is a compiled internal delivery artifact under Frontend authority; this role produces **external** deliverables (client-facing docs, release notes, meeting decks).
6. Sub-skill scripts execute only after main-agent + user explicit confirmation. Many document sub-skills require Python packages (openpyxl / python-docx / pypdf) or system tools (pandoc / ffmpeg / ImageMagick); environment availability must be confirmed before invocation. PR-1 seeds no sub-skills; PR-2 will populate the catalog.
7. Return a component receipt using `load_state: loaded` and one of `changed`, `already_current`, `no_relevant_impact` (default when no sub-skill was invoked), or `blocked`.

Do not modify Trellis workflow, `.trellis/scripts/**`, or any `trellis-*` skill.
