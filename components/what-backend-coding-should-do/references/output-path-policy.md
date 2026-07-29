# 后端写入路径策略

所有组件写入以消费项目根目录为锚点。initializer 的可写 roots 只有：

- `outputs/backend/**`
- `outputs/handoffs/backend-to-bp/**`
- `outputs/handoffs/backend-to-test/**`

两份 compiler 各自只写一个精确 target：

- `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md`
- `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`

`outputs/handoffs/backend-to-frontend/**` 由 PoMaster receiver 拥有，initializer 和 guide
compiler 均不创建、不覆盖。BP、Frontend 或其他组件 outputs 不属于本组件生命周期扫描范围，
也不会被判为越权。

受管相对路径不得是绝对路径、不得包含 `..`；从项目根到来源或目标的任何 symlink、junction
或 reparse point 都会阻断。writer 默认 dry-run，只有 `--confirm` 才写；相同 bytes 不更新
mtime。

Anatomy 原始 evidence path 还必须位于 `.trellis/**` 与整个 `outputs/**` 之外，并拒绝带
`POMASTER-GENERATED` 标记的 Markdown。backend-to-frontend receiver receipt 只由 receiver
自身固定命令读取，不能作为 lifecycle implementation evidence。

旧 `outputs/backend/30_generated/BACKEND-IMPLEMENTATION-BRIEF.md`、
`outputs/BACKEND-ANATOMY.md` 与 `outputs/backend-anatomy/**` 是 migration-only roots。
compiler 发现任一路径即阻断，要求由 PoMaster migration/rollback 流程先归档或移除，禁止新旧双写。
