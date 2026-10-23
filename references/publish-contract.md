# Publish contract

Repository-root `pomaster/**` is the sole editable source. Publish an entire verified snapshot to `<consumer>/.agents/skills/pomaster/` with `scripts/publish_skill.py`; treat that destination as generated and read-only.

Default to dry-run. On confirmation, copy to a sibling staging directory, verify the staged package, replace the destination transactionally, and restore the previous destination if validation or replacement fails. Never patch an existing discovery copy file-by-file.

Publishing may not modify `.trellis/workflow.md`, `.trellis/scripts/**`, `.trellis/.template-hashes.json`, or any `trellis-*` skill. A Trellis upgrade is followed only by PoMaster verification and, if necessary, republishing PoMaster itself.

Ignore rules are shared with `hash_component_tree.IGNORED_NAMES` / `IGNORED_SUFFIXES`, so the copy never carries an artifact that the hash comparison would skip. `--verify-only` fails (`ok: false`, `ignored_artifacts_present`) when a test cache such as `.pytest_cache/` sits inside the published copy; interpreter caches (`__pycache__/`, `*.pyc`) and `.DS_Store` are reported as `ephemeral_artifacts_present` without failing. The next `--confirm` replaces the copy and lists what it removed in `removed_ignored_artifacts`.
