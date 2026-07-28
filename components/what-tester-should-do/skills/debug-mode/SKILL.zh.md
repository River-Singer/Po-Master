---
sop_node: X-DBG
triggers:
  - 调试
  - bug 反复
  - 假设驱动
  - hypothesis driven
  - debug mode
  - reproduce
  - 埋点
  - 归因
owner_component: null
external_dependencies: []
---

# debug-mode（中文影子文档）

## 一句话摘要

假设驱动的调试 SOP：生成假设 → 埋点 `#region DEBUG` 日志 → 重现 → 归因 → 最小修复 → 清理埋点。

## 适用场景

- 同一 bug 反复 fix 反复复现，需要退回到"假设驱动"重新做归因
- 复杂交互 / 时序问题，靠 stack trace 不够，需要有计划地埋点观测
- 与 `trellis-break-loop` 配合：break-loop 做"上一次为什么修不好"的元反思，debug-mode 做"这次怎么找根因并最小修复"

## 产出契约

- **输入**：bug 描述 + 源码路径
- **副作用**：
  - 在项目源码中插入临时 `#region DEBUG ... #endregion DEBUG` 注释块与日志代码
  - 写日志到 `{project_root}/.claude/debug.log`
- **收尾**：定位到根因、完成最小修复后**必须自动清理所有 `#region DEBUG` 埋点与临时日志代码**；`.claude/debug.log` 保留作为归因证据
- **调用方式**：由主 agent 显式引导，用户确认后进入 debug 模式；不由 pomaster 自动触发

## 与 pomaster 组件的边界

- 与 `what-frontend-coding-should-do` 的 `maintain` 模式**互斥**：debug-mode 会临时改代码，maintain 只对当前 diff 做证据核实。二者不应同一 review range 并存。
- 不写 spec、不写 Anatomy；埋点代码不算 committed 变更，PR 前必须清理
- 与 Trellis native 的 `trellis-check` 差异：check 是"我写完了对不对"，debug-mode 是"我写了但错了，怎么找根因"

## overlaps_with

- 待 PR-4 挂入 `vue-debug-guides` 后标记：本 skill 是通用 hypothesis-driven 流程；vue-debug-guides 是 Vue 特定坑的知识库。二者互补，同时命中时先 debug-mode 定位流程、再 vue-debug-guides 查经验坑。

## 外部依赖警告

- 需要**项目自身可运行**以重现 bug；本 skill 不负责启动 dev server / 装依赖
- 若项目根不可写（例如 read-only mount），debug-mode 不适用；应改用其他非侵入式诊断路径
