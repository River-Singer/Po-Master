# what-bp-should-do adapter

Use for BP discovery, product-blueprint consolidation, or maintenance of established BP facts.

1. Verify the package and the BP original/external locks.
2. Read the complete `components/what-bp-should-do/original/SKILL.md` before applying this adapter and follow its phase routing.
3. Load only the references selected by that original entry. When it requests the extended question bank from the upstream absolute source `D:\Vscode Documents\what-bp-should-do\doc\chat-with-gpt\log-20260710-02.md`, resolve that request to the self-contained vendored snapshot `components/what-bp-should-do/external/log-20260710-02.md`. Load it only when extended discovery is required; never access the import source at runtime.
4. Restrict project writes to `outputs/bp/**` and task-local evidence assigned by PoMaster.
5. Preserve the original evidence, approval, status, and iteration semantics. Do not summarize them into a replacement workflow and do not write BP facts into `.trellis/spec/**`.

If the original component permits two incompatible delivery interpretations and no product owner has selected one, return `decision: blocked` instead of choosing for the user.
