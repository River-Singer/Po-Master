# what-frontend-coding-should-do adapter

Use for enterprise Web implementation, existing-feature maintenance, frontend anatomy review, or frontend-to-backend handoff work.

1. Read the complete `components/what-frontend-coding-should-do/SKILL.md` before applying this adapter.
2. Consume normative frontend protocol semantic IDs from the selected Governance Provider; never copy protocol正文 into the component or its project outputs.
3. Keep Design Providers optional and provider-neutral. Missing `ui-ux-pro-max` does not block repository facts, anatomy maintenance, handoff proposals, or work that does not require a new design decision.
4. Restrict project writes to `outputs/FRONTEND-ANATOMY.md`, `outputs/frontend-anatomy/**`, `outputs/handoffs/frontend-to-backend/**`, and task-local receipt/evidence paths assigned by PoMaster.
5. Treat sidecar YAML and narrative fragments as the only editable anatomy source. Treat `FRONTEND-ANATOMY.md` as a deterministic generated handoff, not a normative spec or direct edit target.
6. Return a component receipt using `load_state: loaded` and one of `changed`, `already_current`, `no_relevant_impact`, or `blocked`.

Do not write `.trellis/spec/**`, backend-to-frontend handoff content, Trellis lifecycle files, or another component's directory. Native `trellis-update-spec` owns project code-spec review.
