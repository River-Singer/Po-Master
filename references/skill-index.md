# Skill 索引（v5）

router.py 的唯一数据源。列出所有已挂载到 `references/skills/**` 的外部 skill 与其**触发关键字**、**SOP 节点归属**、**去重与依赖信息**。

新 skill 挂载流程见 `skill-catalog-contract.md`。节点定义与术语表见 `sop-node-map.md`。

## 索引 schema

每条目字段（router.py 读取）：

- `id`：skill 目录名（**唯一**；同一节点内不得重复）
- `path`：相对 `pomaster/` 的目录（例：`references/skills/N0-intake/check-project-structure`）
- `sop_node`：主节点 ID（`sop-node-map.md` 定义之一）
- `triggers`：中英双语关键字数组（router 关键字命中打分用）
- `owner_component`：`null` 或 `frontend-hard-spec` / `what-bp-should-do` / …
- `external_dependencies`：数组
- `overlaps_with`：可能替代/协同的其他 skill id 数组
- `execution_hint`：固定为 `manual_invoke_only`
- `summary_zh`：一句话中文摘要
- `notes`：可选，特殊警告

## 已挂载 skill 清单

### N0 · 仓库审计 / 需求审查

```yaml
- id: check-project-structure
  path: components/what-architect-should-do/skills/check-project-structure
  sop_node: N0
  triggers:
    - 仓库审查
    - 项目结构审查
    - 目录结构
    - 代码结构合理性
    - 十轴模型
    - repo audit
    - project structure
    - directory review
  owner_component: what-architect-should-do
  external_dependencies: []
  overlaps_with: []
  execution_hint: manual_invoke_only
  summary_zh: 用十轴模型审查一个仓库的目录/文件结构是否合理，输出结构化 Markdown 审查报告。
  notes: 纯 prompt，无脚本；适合冷启动仓库或接手陌生项目时使用。
```

### N5 · 质量与测试

```yaml
- id: frontend-quality-architecture-gate
  path: components/what-tester-should-do/skills/frontend-quality-architecture-gate
  sop_node: N5
  triggers:
    - 前端质量门禁
    - 提测前
    - 联调前
    - 发布前
    - 质量闭环
    - 前端测试计划
    - 测试范围
    - CODE ARCH SMOKE BUSINESS NF
    - frontend quality gate
    - pre-release gate
    - test plan
  owner_component: what-tester-should-do
  external_dependencies:
    - Node.js
    - ESLint（可选：项目自带）
    - Vitest（可选：项目自带）
    - Playwright（可选：项目自带）
    - dependency-cruiser（可选：项目自带）
    - Lighthouse（可选：项目自带）
  overlaps_with: []   # PR-1 只挂 N5 一个；vue-testing / webapp-testing 待 PR-3 挂入后再标
  execution_hint: manual_invoke_only
  summary_zh: 事前-事中-事后三阶段闭环的前端质量/架构综合验收（CODE/ARCH/SMOKE/BUSINESS/NF 五类），含 4 个 mjs 脚本与 HTML 报告模板。
  notes: 本 skill 有 scripts/，但 pomaster 不主动调用；由主 agent 与用户显式确认后 node 执行。不允许自动 npm install。
```

### X-DBG · 调试诊断

```yaml
- id: debug-mode
  path: components/what-tester-should-do/skills/debug-mode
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
  owner_component: what-tester-should-do
  external_dependencies: []
  overlaps_with: []   # vue-debug-guides 待 PR-3 挂入后再标
  execution_hint: manual_invoke_only
  summary_zh: "假设驱动的调试 SOP：生成假设 → 埋点 #region DEBUG 日志 → 重现 → 归因 → 最小修复 → 清理埋点。"
  notes: "会临时修改源码（插入 #region DEBUG）并写 {project_root}/.claude/debug.log；结束时会自动清理埋点。"
```

## 后续 PR 待挂载（占位）

以下 skill 已在盘点范围内，但**不在 PR-1 落地**。列出仅供参考，不参与 router 索引。

### PR-2 目标：N2 视觉设计 + N7 文档交付物

- `visual-design-execution-pack`（N2）
- `brand-guidelines`（N2，overlaps_with visual-design-execution-pack）
- `canvas-design`（N2）
- `frontend-design`（N2，overlaps_with visual-design-execution-pack）
- `theme-factory`（N2，overlaps_with visual-design-execution-pack）
- `algorithmic-art`（N2 / N7）
- `docx` / `pdf` / `pptx` / `xlsx`（N7）
- `doc-coauthoring` / `internal-comms`（N7）
- `slack-gif-creator`（N7）

### PR-3 目标：N3 前端准备 + N4 实施 + N5 剩余测试

- `frontend-architecture-advisor`（N3）
- `vue-best-practices` / `vue-router` / `vue-pinia` / `vue-jsx` / `vue-options-api`（N4）
- `create-adaptable-composable`（N4）
- `web-artifacts-builder`（N4 / N7）
- `vue-testing`（N5，overlaps_with frontend-quality-architecture-gate）
- `webapp-testing`（N5，overlaps_with frontend-quality-architecture-gate）

### PR-4 目标：横向切面（X-EXT / X-META / X-REF）

- agent-browser 系 7 个：`agentcore` / `core` / `derive-client` / `dogfood` / `electron` / `slack` / `vercel-sandbox`（X-EXT，均依赖 Rust CLI + Chrome for Testing）
- `vue-debug-guides`（X-DBG，overlaps_with debug-mode）
- `skill-creator` / `mcp-builder`（X-META）
- `claude-api`（X-REF）

### PR-5 目标：router 混合升级

- 关键字命中 < 阈值时退回 "主 agent 自读 skill-index.md"
- 补 skill 使用统计（可选，写 `outputs/.pomaster/router-log/`）
