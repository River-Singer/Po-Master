# Publish contract

Repository-root `pomaster/**` is the sole editable source. Publish an entire verified snapshot to `<consumer>/.agents/skills/pomaster/` with `scripts/publish_skill.py`; treat that destination as generated and read-only.

Default to dry-run. On confirmation, copy to a sibling staging directory, verify the staged package, replace the destination transactionally, and restore the previous destination if validation or replacement fails. Never patch an existing discovery copy file-by-file.

Publishing may not modify `.trellis/workflow.md`, `.trellis/scripts/**`, `.trellis/.template-hashes.json`, or any `trellis-*` skill. A Trellis upgrade is followed only by PoMaster verification and, if necessary, republishing PoMaster itself.
