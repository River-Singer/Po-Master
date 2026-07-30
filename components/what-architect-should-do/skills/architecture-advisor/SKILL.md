---
name: architecture-advisor
description: Frontend component capability selection advisor - the forced 7-step selection pipeline (capability inventory -> family identification -> high-risk selection -> POC -> registry -> vendor adapter -> page development admission) plus the Component Architecture Gate checklist that yields COMPONENT_ARCHITECTURE_READY / PAGE_DEVELOPMENT_BLOCKED. Use when a feature needs complex/high-risk components (Data Grid, charts, rich text, code editor, file upload, PDF, date, tree), before page development is authorized, or when a component selection gate blocks a task.
---

# 前端架构顾问（Architecture Advisor）

## 概述

前端架构顾问是组件能力选型的**强制 7 步编排者**：把"业务和页面能力盘点 -> 组件家族识别 -> 高风险组件技术选型 -> POC -> 组件注册表 -> Vendor Adapter -> 页面开发准入"串成一条不可跳步的决策链，并以 **Component Architecture Gate** 收口，产出 `COMPONENT_ARCHITECTURE_READY`（放行页面开发）或 `PAGE_DEVELOPMENT_BLOCKED`（阻断）。

**为什么需要这个 skill**：AG Grid 这类问题的本质，不是"用错了组件"，而是项目在**没有完成"表格能力选型"**的情况下，AI 已经先用其他 Grid 或自制表格开始开发。后续再切换 AG Grid，实际上是在做一次**架构迁移**，而不是简单换组件。本 skill 在页面开发前强制走完选型决策链，让"先开发后迁移"不可能发生。

**与现有治理的关系（前置/wrap，不重定义）**：
- 复用 `component-selection-register.yaml` 事实源（由 `pomaster prepare` 的 `compile_frontend_governance_factsources.py` 自动 derive+scaffold，P0 闭环 + P1-4 已落地），其选型状态机 `UNASSESSED -> REQUIREMENTS_DEFINED -> CANDIDATE -> POC_REQUIRED -> POC_PASSED -> APPROVED` 是本 skill 7 步的事实载体。
- 复用 `frontend-planner` 阶段 3 的 `component_selection` hook check（高风险组件须 APPROVED）。本 skill 不重定义该 check，而是把"如何让一个高风险组件走到 APPROVED"展开成 7 步。
- 与 `foundation-governance` 互补：foundation 建立样式/Token/第三方接入规则的基础层（"组件从哪里来、第三方归谁管"），本 skill 建立**组件能力选型决策链**（"这个页面到底需要哪种能力、选哪个组件、要不要 POC"）。

## 调用方式

**必须显式调用，禁止隐式触发。**

- 仅通过用户显式要求"组件选型""能力选型""架构顾问""Component Architecture Gate""这个页面用什么组件"等时触发
- AI 不得在未被要求的情况下自动执行此 skill
- 开始执行时必须向用户宣布："正在使用 architecture-advisor 技能进行组件能力选型编排"

## 何时使用

- 页面开发授权前，识别到该页面涉及复杂/高风险组件（Data Grid / 图表 / 富文本 / 代码编辑器 / 文件上传 / PDF / 日期 / 树）
- `frontend-planner` 阶段 3 的 `component_selection` check 阻断、且用户不知如何让组件走到 APPROVED 时
- 准备引入新的第三方组件库前（与 `foundation-governance` 的第三方接入规则配合）
- 已选定某组件但不确定"所有表格是否都该用它"时

## 强制 7 步选型流程

```text
Step 1：业务和页面能力盘点
Step 2：组件家族识别
Step 3：高风险组件技术选型
Step 4：POC
Step 5：组件注册表
Step 6：Vendor Adapter
Step 7：页面开发准入
```

### Step 1：业务和页面能力盘点

从 BP 蓝图 + `02_process-task-interface.yaml` 的页面能力出发，列出本页面/本 feature 需要的能力（不是组件名）。区分"普通列表"还是"复杂数据网格"、"普通输入"还是"公式编辑器"、"普通附件"还是"大文件分片上传"。能力盘点的颗粒度决定后续是否触发高风险选型。

### Step 2：组件家族识别

把能力归入家族（log-2 §1）：按钮 / 输入 / 选择 / 弹窗 / 表格 / 图表 / 文件 / 布局 / 反馈。每个家族在本项目应有唯一正式实现（见 `component-selection-register.yaml`）。能力跨家族时，先确认每个家族的正式实现是否已存在。

### Step 3：高风险组件技术选型

对高风险家族（表格 / 图表 / 富文本 / 代码编辑器 / 文件上传 / PDF / 日期 / 树）做显式技术选型：候选库比较（功能 / 维护 / 许可 / 安全 / 包体 / 替代成本，log-2 选型表为模板）。**不得跳过比较直接用"项目已安装的库"**。结果写入 `component-selection-register.yaml`，状态进 `CANDIDATE`。

### Step 4：POC

高风险组件选型前**必须**做 POC（log-2 §9）。POC 不需要做完整页面，但**必须验证项目最困难的场景**，不能只验证"能显示一个表格"。例如 AG Grid 的 POC 至少应验证：大数据量虚拟化滚动、单元格编辑、校验状态、空值/边界值、与项目 Token/主题同步。POC 通过 -> 状态 `POC_PASSED`。

### Step 5：组件注册表

把选型结果登记进 `component-selection-register.yaml`：语义 ID（`CONTROL.CHECKBOX` / `DATA.EDITABLE_GRID` 等）+ 中文名 + `category` + `canonical_implementation`（component+import+file）+ `vendor_adapter` + 状态。无合适组件时创建 `COMPONENT-GAP` 记录，不得自行创造"看起来不错"的组件；阻断性 gap 必须先解决。

### Step 6：Vendor Adapter

高风险第三方组件建立适配层：在 `vendor-adapter-registry.yaml` 声明 `{library, version, purpose, adapter_dir (唯一可 import 目录), direct_usage_in_business_pages: forbidden, token_mapping}`。业务页面只 import 项目适配组件（如 `MasterEditableGrid`），不 import 底层库（如 `ag-grid-vue3`）。只允许适配目录（如 `src/shared/grid/`）引用底层库。

### Step 7：页面开发准入

以下条件**全部**满足才允许进入页面开发：

```text
架构已确认
+ 设计 Token 已确认
+ 页面模板已确认
+ 所需组件已 APPROVED
+ 第三方适配层已确认
+ 页面状态已确认
+ API 契约达到最低就绪条件
```

任一项缺失 -> `PAGE_DEVELOPMENT_BLOCKED`，不得开始页面开发。

## Component Architecture Gate

页面开发前的最终门禁（log-2 §15），逐项核验：

- 组件家族已经确定
- P0 组件已经登记
- 当前页面所需组件已经登记
- 每个组件有唯一正式实现
- 所有组件状态为 `APPROVED`
- 第三方库不得直接侵入业务页面
- 高风险组件已经完成 POC
- Vendor Adapter 已经创建
- 组件 Token 已经映射
- 组件测试策略已明确
- 不存在阻断性的 `COMPONENT-GAP`
- 自动检查规则已经启用

**全部通过 -> `COMPONENT_ARCHITECTURE_READY`（放行页面开发）**
**任一未过 -> `PAGE_DEVELOPMENT_BLOCKED`（阻断）**

## 已选定后也不能任意使用

选定 AG Grid 不代表所有表格都用 AG Grid，否则简单表格也会过重。AI 必须按**能力匹配**，不得按"项目已安装了什么"选择：

```text
简单只读数据      -> AppTable
标准后台列表      -> MasterDataTable
复杂编辑和分析    -> MasterEditableGrid
```

## 如何防止 AI 偷偷使用其他 Grid（三重防线）

选定高风险组件后，需同时做文档约束 + 依赖约束 + 自动检查（log-2 §13）：

- **文档规则**：所有复杂表格必须用 `MasterDataGrid` / `MasterEditableGrid`；业务页面禁止直接 import 底层库
- **依赖规则**：只允许适配目录（如 `src/shared/grid/`）引用底层库；禁止 `src/pages/`、`src/widgets/`、`src/features/`、`src/entities/` 直接 import
- **自动检查**：ESLint 或扫描脚本 -> 非适配目录发现底层库 import -> 构建失败；未经 ADR 不得引入其他同类库（handsontable / tabulator / slickgrid / vxe-table 等）

## 与现有 hard-spec 协议的关系（避免重复）

universal frontend-hard-spec 已部分覆盖：协议 24（搜索已有组件 / 不跨目录引用 / 第二个消费者出现时提升层级）、11（引入前检查现有能力/维护/许可/安全/包体/替代）、03（acceptance gate）、02（写代码前读协议 + Change Plan）。本 skill 不重写这些协议正文，而是把"高风险组件从识别到 APPROVED"的 7 步编排成强制流程，并把 `component-selection-register` / `vendor-adapter-registry` 事实源接入 `frontend-planner` 阶段 3 门禁。**高风险组件 POC 强制条款**（log-2 §9）目前协议 11/24 仅原则，strengthen-protocol 升 MUST 留独立任务（见 v3 snapshot batch 1 后）。

## 执行流程

1. 读 `02_process-task-interface.yaml` 的页面能力 + `component-selection-register.yaml` 现状
2. 走 7 步：能力盘点 -> 家族 -> 高风险选型 -> POC -> 注册表 -> Vendor Adapter -> 准入
3. 逐项核验 Component Architecture Gate，给出 `COMPONENT_ARCHITECTURE_READY` / `PAGE_DEVELOPMENT_BLOCKED` 判定
4. block 项给出"如何满足"指引（指向对应 step / 事实源 / 命令）
5. 全过后提示用户运行 `task.py planner-gate <task> --status passed --stage development` 录入门禁

## 输出契约（pomaster 集成）

本 skill 每次调用产出至：

`outputs/skill-invocations/<YYYYMMDD-HHMMSS>-architecture-advisor/`

包含：

- `report.md` - 主报告（Markdown），承载 7 步选型编排结果、Component Architecture Gate 逐项核验（✅/❌）、block 项的"如何满足"指引、当前 `component-selection-register.yaml` / `vendor-adapter-registry.yaml` 快照
- `summary.html` - 面向人类的最终汇报（HTML），把 7 步流程 + Gate 状态渲染为可视化流程图或评分表
- `artifacts/`（可选）- 若生成了能力盘点表、家族分类表、候选库比较表等辅助资料，放此目录

**说明**：
- 本 skill 是**纯 prompt**，不带脚本；主 agent 在生成完中文 Markdown 报告后，自行渲染一份 HTML 汇总
- 选型编排的**完整正文**归入 `report.md`；`summary.html` 只做摘要（7 步状态 + Gate 判定 + 阻断项 + 满足指引链接回 `report.md`）
- 本 skill 只读事实源并给出 pass/block 判定与指引；`component-selection-register` / `vendor-adapter-registry` 由 `pomaster prepare`（`compile_frontend_governance_factsources.py`）自动生成骨架，决策字段（状态机推进、POC 记录、adapter_dir）由人工填写，本 skill 不直接写这些文件

---

> 作者：Paco | 版本：1.0.0 | 创建于 2026-07-30 | 依据：doc/log-20260730-2.md §1/§9/§12-§15 + 父任务 07-30-frontend-governance-gap-triage 分流表（row 3/8/17 -> new-skill）
