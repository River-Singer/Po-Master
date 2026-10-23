# Skill 索引

`router.py` 的唯一数据源。它列出可推荐路由项及其**触发关键字**、**SOP
节点归属**、**去重与依赖信息**。Role-owned sub-skill 位于
`components/<role>/skills/<skill>/`；无 role owner 的 cross-cutting skill
才位于 `references/skills/<node>/<skill>/`。Backend lifecycle/receiver 是
已登记的 core-mode 例外；其余 core component 不因存在于包内就自动成为
Router 条目。

新 skill 挂载流程见 `skill-catalog-contract.md`。节点定义与术语表见 `sop-node-map.md`。

## 成熟度

每个 skill 的成熟度跟随其 `owner_component`，记录在 `manifests/components.lock.yaml`
的 `maturity` 字段（NOT_STARTED / SCAFFOLDED / FOUNDATIONAL / PARTIAL / OPERATIONAL /
HARDENED / MATURE）。`router.py` 只读下方 YAML 块做推荐，不解析成熟度；成熟度仅用于
向人类和主 agent 如实表达"该 skill 做到多深"。当前快照（2026-07-31）：

- `what-bp-should-do`（HARDENED）、`frontend-hard-spec`（MATURE）、`what-frontend-coding-should-do`（OPERATIONAL）承载的 skill 可在真实任务上运行。
- `what-architect-should-do`（SCAFFOLDED）下的 `foundation-governance` / `frontend-planner` / `architecture-advisor` / `entropy-audit` 多为纯 prompt companion，部分扫描器脚本仍为占位。
- `what-tester-should-do`（FOUNDATIONAL）下的 skill 有脚本但未完全接入 P-gate 自动化。
- `what-designer-should-do`（SCAFFOLDED）已挂入 `visual-design-execution-pack`（纯 prompt，校验由 frontend component 的编译器承担）；其余 5 个视觉 skill 待 PR-3。
- `what-documenter-should-do`（NOT_STARTED）的 `skills/` 仍为空。

## 索引 schema

每条目字段（router.py 读取）：

- `id`：skill 目录名（**唯一**；同一节点内不得重复）
- `path`：相对 `pomaster/` 的目录（例：
  `components/what-architect-should-do/skills/check-project-structure`，或无
  role owner 时的 `references/skills/X-ext/example-skill`）
- `sop_node`：主节点 ID（`sop-node-map.md` 定义之一）
- `triggers`：中英双语关键字数组（router 关键字命中打分用）
- `owner_component`：`null` 或 `frontend-hard-spec` / `what-bp-should-do` / …
- `mode`：组件执行模式；普通 backend 开发使用 `backend-lifecycle`，纯 proposal 审查使用 `receiver-only`
- `required_dependencies`：本路由必须同时加载的 PoMaster component ID 数组
- `external_dependencies`：数组
- `overlaps_with`：可能替代/协同的其他 skill id 数组
- `execution_hint`：固定为 `manual_invoke_only`
- `summary_zh`：一句话中文摘要
- `notes`：可选，特殊警告

## 已挂载 skill 清单

### N4/N6/N8 · Backend 生命周期与契约接收

普通 Backend 开发、实现、维护与收口进入完整 lifecycle，并要求
`backend-hard-spec`。仅审阅 Frontend 发来的 proposal 时进入 receiver-only，不初始化
`outputs/backend/**`，不编译 Backend Brief/Anatomy。

```yaml
- id: backend-lifecycle
  path: components/what-backend-coding-should-do
  sop_node: N4
  triggers:
    - 后端开发
    - 后端实现
    - 后端维护
    - 后端收口
    - 后端生命周期
    - backend development
    - backend implementation
    - backend maintenance
    - backend closeout
  owner_component: what-backend-coding-should-do
  mode: backend-lifecycle
  required_dependencies:
    - backend-hard-spec
  external_dependencies: []
  overlaps_with: []
  execution_hint: manual_invoke_only
  summary_zh: 运行 backend lane 的 prepare/maintain/closeout/status/recover，并以 backend-hard-spec 作为必需治理基线。
  notes: 使用 scripts/pomaster.py --lane backend；不得替代纯 frontend proposal 的 receiver 审查。

- id: backend-contract-review
  path: components/what-backend-coding-should-do
  sop_node: N6
  triggers:
    - 前端 proposal 审查
    - 后端契约接收
    - 后端契约审查
    - frontend proposal review
    - backend contract intake
    - backend contract review
  owner_component: what-backend-coding-should-do
  mode: receiver-only
  required_dependencies: []
  external_dependencies: []
  overlaps_with: []
  execution_hint: manual_invoke_only
  summary_zh: 只运行 backend-to-frontend receiver 的 prepare/compile，绑定 exact proposal、OpenAPI、owner 与 receipt。
  notes: 不初始化 backend lifecycle outputs，不运行 provider sync，不编译 Backend Brief/Anatomy。
```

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

### N3 · 前端准备（架构选型 + 基础治理 + 规划门禁）

```yaml
- id: foundation-governance
  path: components/what-architect-should-do/skills/foundation-governance
  sop_node: N3
  triggers:
    - 前端基础治理
    - 样式生效模型
    - CSS 加载顺序
    - 全局样式入口
    - scoped global 边界
    - class 命名
    - 第三方组件接入
    - Design System 所有权
    - 迁移闭环
    - CSS 权重战争
    - foundation governance
    - css cascade model
    - style entry point
    - vendor adapter
  owner_component: what-architect-should-do
  external_dependencies: []
  overlaps_with:
    - frontend-planner
  execution_hint: manual_invoke_only
  summary_zh: 正式开发前建立前端基础治理层——CSS 生效模型、唯一全局样式入口与加载顺序、scoped/global/module 边界、class 命名、第三方接入规则、Design System 所有权、例外机制、迁移闭环、静态扫描与 AI 禁止项。
  notes: 纯 prompt，无脚本；建立项目侧事实源（样式入口、component-selection-register、vendor 接入清单、例外台账、迁移台账、熵增基线），不写入 managed .trellis/spec/frontend baseline；与 frontend-planner 的组件选型门禁互补。

- id: frontend-planner
  path: components/what-architect-should-do/skills/frontend-planner
  sop_node: N3
  triggers:
    - 前端规划
    - 阶段门禁
    - 规划员门禁
    - 进入开发前检查
    - P2 授权
    - 组件选型门禁
    - POC 门禁
    - 前端阶段门禁
    - frontend planner
    - planner gate
    - stage gate
    - pre-development gate
    - component selection gate
  owner_component: what-architect-should-do
  external_dependencies: []
  overlaps_with:
    - foundation-governance
  execution_hint: manual_invoke_only
  summary_zh: 前端 4 阶段（蓝图/UIUX/开发/治理）门禁编排者，提供进入 check 清单 + 通过/阻断语义 + 如何满足，并说明阻断 hook 读什么、何时阻断。
  notes: 纯 prompt，无脚本；hook 由 install_spec_enforcement.py 注入（双层阻断 (c) cmd_start + (a-prime) PreToolUse deny），本 skill 是 companion 文档，只读事实源给 pass/block 判定，不写 task.json/lifecycle；wrap 现有 P0–P7 门禁，不重定义。

- id: architecture-advisor
  path: components/what-architect-should-do/skills/architecture-advisor
  sop_node: N3
  triggers:
    - 组件选型
    - 能力选型
    - 架构顾问
    - 组件选型门禁
    - Component Architecture Gate
    - 高风险组件选型
    - POC 门禁
    - 页面开发准入
    - architecture advisor
    - component selection pipeline
    - component architecture gate
  owner_component: what-architect-should-do
  external_dependencies: []
  overlaps_with:
    - frontend-planner
    - foundation-governance
  execution_hint: manual_invoke_only
  summary_zh: 组件能力选型强制 7 步（能力盘点->家族->高风险选型->POC->注册表->Vendor Adapter->页面开发准入）+ Component Architecture Gate，产出 COMPONENT_ARCHITECTURE_READY / PAGE_DEVELOPMENT_BLOCKED。
  notes: 纯 prompt，无脚本；复用 component-selection-register / vendor-adapter-registry 事实源（pomaster prepare 自动生成骨架），把 frontend-planner 阶段3 的 component_selection check 展开成 7 步编排；COMPONENT_ARCHITECTURE_READY 真状态机写 task.json defer 到后续 hook 任务。

- id: entropy-audit
  path: components/what-architect-should-do/skills/entropy-audit
  sop_node: N3
  triggers:
    - 熵增审计
    - 前端熵增
    - 架构漂移扫描
    - 治理降级
    - 定期审计
    - 技术债审计
    - entropy audit
    - frontend entropy
    - architecture drift scan
    - governance degraded
  owner_component: what-architect-should-do
  external_dependencies: []
  overlaps_with:
    - foundation-governance
    - frontend-planner
  execution_hint: manual_invoke_only
  summary_zh: 前端熵增持续审计程序--18 项指标（未登记组件/同语义组件/!important/原生控件/死代码/多套状态库等）+ 趋势基线 + 阈值降级 FRONTEND_GOVERNANCE_DEGRADED。
  notes: 纯 prompt，无脚本；是 frontend-planner 阶段4 熵增审计 scan 的执行引擎，读 foundation-governance 建立的事实源；可执行扫描器脚本 entropy_scan.py defer 到独立任务（避免声明-实现漂移 + 与 v3 snapshot batch 1 解耦）。
```

### N2 · 视觉设计与 Handoff

原型到表现层（UX 五层第 5 层）的提取 SOP。仅当项目设计基线为
`prototype-derived` 时适用；产出物 `prototype-visual-spec.yaml` 由主 agent 落盘，
designer role 自身无 `outputs/**` 写权限。

```yaml
- id: visual-design-execution-pack
  path: components/what-designer-should-do/skills/visual-design-execution-pack
  sop_node: N2
  triggers:
    - 原型提取样式
    - 表现层提取
    - 原型到 tokens
    - 视觉规范提取
    - design tokens 提取
    - 设计变量提取
    - 是否照搬原型样式
    - prototype to tokens
    - surface layer extraction
    - visual design extraction
    - design token extraction
  owner_component: what-designer-should-do
  external_dependencies: []
  overlaps_with: []   # brand-guidelines / frontend-design / theme-factory 待 PR-3 挂入后再标
  execution_hint: manual_invoke_only
  summary_zh: 原型表现层提取 SOP——先拍定 style_adoption（copy/adapt/reference-only），再按 8 类 token 语义化提取并落入 Token 唯一事实源，产出 prototype-visual-spec.yaml。
  notes: 纯 prompt，无脚本；校验由 what-frontend-coding-should-do 的 compile_frontend_prototype_extraction.py 承担（避免同一门禁两处实现）。仅在 design_baseline.baseline_source == prototype-derived 时适用；UX 内容层（范围/结构/框架）不属本 skill。
```

### N5 · 质量与测试

```yaml
- id: quality-architecture-gate
  path: components/what-tester-should-do/skills/quality-architecture-gate
  sop_node: N5
  triggers:
    - 前端质量门禁
    - 后端质量门禁
    - 提测前
    - 联调前
    - 发布前
    - 质量闭环
    - 前端测试计划
    - 后端测试计划
    - 测试范围
    - 控件数据流
    - 控件数据流审计
    - 验证计划
    - 验证计划执行
    - CODE ARCH SMOKE BUSINESS NF
    - frontend quality gate
    - backend quality gate
    - pre-release gate
    - test plan
    - control data flow
    - verification plan
    - plan run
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
  summary_zh: 事前-事中-事后三阶段闭环的质量/架构综合验收（CODE/ARCH/SMOKE/BUSINESS/PERFORMANCE/SECURITY/COMPATIBILITY/NF 八类），包含验证计划真实执行、失败诊断，以及前端控件数据流的静态审计与运行时确认分层；主 agent 按文档规则探测项目目标后分派 frontend-checks 或 backend-checks 子流程。
  notes: 本 skill 有 scripts/；由主 agent 在已确认的测试范围内执行，禁止自动 npm install。POMaster vNext CLI 在座时，N5 固定链为 plan compile → plan run --diagnose-on-failure → 运行时确认候选 → replay-against-spec → closeout；CLI 缺席时按本 SKILL.md 手工执行并把未执行项记为 NOT_RUN。目标探测是 SKILL.md §2.5 的主 agent 文档规则；覆盖率门禁（含执行类覆盖率）见 scripts/coverage-gate.mjs。

- id: replay-against-spec
  path: components/what-tester-should-do/skills/replay-against-spec
  sop_node: N5
  triggers:
    - 对照 spec 复盘
    - 复盘代码对照 spec
    - 规范一致性复盘
    - 条款复盘
    - MUST NOT 复盘
    - MUST 复盘
    - replay against spec
    - spec compliance replay
    - code versus spec
    - code vs spec
  owner_component: what-tester-should-do
  external_dependencies: []
  overlaps_with:
    - quality-architecture-gate
  execution_hint: manual_invoke_only
  summary_zh: 对照当前 .trellis/spec 条款、代码与证据执行语义复盘，输出 MUST/MUST NOT、责任矩阵和测试覆盖 checklist，最终裁决仍由主 agent 与用户完成。
  notes: 与 quality-architecture-gate 的 ARCH 结构检查互补；脚本只收集清单并写统一 skill invocation 根，不自动给出 closeout 裁决。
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
- `vue-testing`（N5，overlaps_with quality-architecture-gate）
- `webapp-testing`（N5，overlaps_with quality-architecture-gate）

### PR-4 目标：横向切面（X-EXT / X-META / X-REF）

- agent-browser 系 7 个：`agentcore` / `core` / `derive-client` / `dogfood` / `electron` / `slack` / `vercel-sandbox`（X-EXT，均依赖 Rust CLI + Chrome for Testing）
- `vue-debug-guides`（X-DBG，overlaps_with debug-mode）
- `skill-creator` / `mcp-builder`（X-META）
- `claude-api`（X-REF）

### PR-5 目标：router 混合升级

- 关键字命中 < 阈值时退回 "主 agent 自读 skill-index.md"
- 补 skill 使用统计（可选，写 `outputs/.pomaster/router-log/`）
