---
name: foundation-governance
description: Establish the frontend foundation governance layer before any page is built - CSS生效模型、唯一全局样式入口与加载顺序、scoped/global/module边界、class命名、第三方组件接入规则、Design System所有权、例外机制、迁移闭环、静态扫描与AI禁止项。Use when starting a frontend project, before component/page development, or when auditing why visually-similar UIs are not actually unified.
---

# 前端基础治理（Foundation Governance）

## 概述

在正式开发任何页面之前，必须先建立前端最基础的"样式生效模型、组件来源治理和第三方组件接管规则"。这一层位于架构（FSD/BFF/Token）之下，是 AI Coding 时代最容易被跳过、却最容易在后期放大成系统性崩盘的缺口。

**核心问题**：视觉上暂时差不多 ≠ 底层使用的是同一套组件和样式系统。人类开发者可能凭经验保持一致，但 AI 会看到多个可行方案并分别使用（原生 HTML、自定义 CSS、scoped 样式、UI 组件库、AG Grid 内部组件、页面局部覆盖、行内样式、第三方主题参数），后期要求"全部复选框统一"时，AI 面对的是五种完全不同的实现，修改一个 class 根本不可能全部生效。

本 skill 负责在正式开发前锁定以下基础层（正确顺序）：

```text
第 0 层：浏览器和 CSS 生效模型
第 1 层：全局样式入口（唯一入口 + 加载顺序）
第 2 层：Token 和基础样式
第 3 层：组件来源治理（见 component-selection-register）
第 4 层：第三方组件接入
第 5 层：页面和业务组件
第 6 层：FSD、状态、接口等架构
```

## 调用方式

**必须显式调用，禁止隐式触发。**

- 仅通过用户显式要求"建立前端基础治理""锁定样式入口""CSS 生效模型"等时触发
- AI 不得在未被要求的情况下自动执行此 skill
- 开始执行时必须向用户宣布："正在使用 foundation-governance 技能建立前端基础治理"
- 本 skill 与 `frontend-planner`（4 阶段门禁）和 `check-project-structure`（目录结构审查）互补：本 skill 建立"样式从哪里来、组件是谁、第三方归谁管"的基础事实，planner 在阶段门禁中核验这些事实是否存在

## 何时使用

- 新前端项目正式开发前（先于任何页面/组件开发）
- 接手既有项目，发现样式/组件来源混乱时做"样式与组件考古"
- 准备引入新的第三方组件库（AG Grid / ECharts / Monaco 等）前
- "统一所有 XX 组件"任务发现底层实现不一致时
- 审计为什么视觉一致的组件实际不可维护

## 第 0 层：CSS 生效模型

至少需要明确以下五个因素，否则 AI 会靠堆选择器和 `!important` 强制生效。

### 1. Source Order（加载顺序）

选择器权重相同时，后加载的样式覆盖前面的。因此**必须固定全局加载顺序**，不允许页面任意追加全局文件。

### 2. Specificity（选择器权重）

AI 为了"让它生效"很容易不断加深选择器（`.page .form .row .checkbox`）甚至滥用 `!important`，最终形成 CSS 权重战争。需要明确：差异应通过 Variant/Token 解决，而不是堆权重。

### 3. Scope（作用域）

- `scoped` 样式只作用于当前组件，父组件的 scoped 默认不进入子组件内部
- 第三方组件内部 DOM 普通 scoped 规则通常不会直接命中，需要：主题参数 / 全局覆盖 / `:deep()` / 官方扩展点 / 自定义 Renderer
- 必须明确哪些样式是全局的，哪些是局部的

### 4. Inheritance（继承）

字体、颜色等部分属性可继承；宽度、边框、圆角通常不会自动继承。父级 `border-radius` 不会让内部复选框自动变圆角。

### 5. Shadow DOM / CSS Injection

有些组件使用 Shadow DOM 或运行时注入 CSS（如 AG Grid Theming API 运行时向 `document.head` 注入样式）。必须知道第三方样式何时注入、你的覆盖规则何时加载、Theme 参数在哪里设置。

## 第 1 层：唯一全局样式入口 + 加载顺序

Vue/Vite 工程建议明确唯一入口：

```text
src/
├─ main.ts                # 只加载一个入口：import './styles/index.css'
└─ styles/
   ├─ index.css           # 唯一入口，固定加载顺序
   ├─ tokens.css          # Design Tokens（颜色/字号/间距/圆角/层级）
   ├─ reset.css           # 浏览器归一化
   ├─ base.css            # 应用级基础
   ├─ typography.css      # 排版
   ├─ layout.css          # 布局规则
   ├─ utilities.css       # 有限工具类
   └─ vendors/
      └─ ag-grid.css      # 第三方覆盖（按厂商分文件）
```

`index.css` 明确加载顺序：Tokens -> Reset -> Base -> Typography -> Layout -> Vendor overrides -> Utilities。**AI 不得在任意页面重复加载全局文件。** 具体入口文件名/路径属框架相关，由项目 overlay 决定（universal 协议不规定目录名）。

## 第 2 层：Token 和基础样式

颜色、字号、间距、圆角、边框、阴影、层级、动效、尺寸、响应式断点、焦点系统、图标系统统一由 `tokens` 管理。引用 CSS 变量前 MUST 确认它在当前唯一加载的令牌源中定义（不得引用 Ghost Token）；`z-index` 只能来自层级 token；`!important` 默认禁止。

## scoped · global · module 边界

每一类样式只能有一个权威位置：

| 样式内容 | 权威位置 |
|---|---|
| 颜色/字号/间距/圆角 | `tokens.css` |
| HTML 基础行为 | `reset.css` / `base.css` |
| 页面整体布局 | Layout / Page |
| 通用 Button/Checkbox | Design System Component |
| AG Grid 整体视觉 | AG Grid Theme |
| AG Grid 局部特殊状态 | `vendors/ag-grid.css` 或 Cell Renderer |
| 单个业务状态 | Feature/Entity 的语义 class |
| 临时页面修复 | 禁止，或必须登记例外 |

不能同时存在 tokens、shared 组件、页面 CSS、厂商 CSS、Cell Renderer 多处各定义同一组件。scoped vs CSS-module 的具体写法属框架相关（universal 协议不规定 Vue/React/Svelte 写法），由项目 overlay 决定。

## class 命名

class 不是稳定索引（scoped CSS / CSS Modules / 自动生成 class / 第三方内部 class / Theme / Headless / 原生元素都会让 class 不稳定）。稳定索引是**语义组件 ID**（见 `component-selection-register`）。class 命名规则属项目 overlay，但必须存在并登记；禁止业务页面新建全局 class 覆盖基础组件。

## 四层注册表（Token / Component / Pattern / Vendor Adapter）

前端基础治理的事实源是四层注册表，全部位于 `outputs/frontend/10_planned/`，由 `compile_frontend_governance_factsources.py` + `compile_frontend_page_composition.py` 产出：

| 层 | 事实源 | 作用 |
|---|---|---|
| Token Registry | `style-ownership-registry.yaml` | 唯一全局样式入口、Token 事实源、每层样式所有者 |
| Component Registry | `component-registry.yaml` | 允许使用的标准组件静态字典（语义 capability_id -> 实现） |
| Pattern Registry | `pattern-registry.yaml` | 多组件组合模式（PATTERN.* -> composes[]） |
| Vendor Adapter Registry | `vendor-adapter-registry.yaml` | 第三方库适配层（library -> adapter_dir，业务页禁止直接 import） |

**初始组件集**：新项目的 `component-registry.yaml` / `pattern-registry.yaml` 由包级 seed 资产开箱填充，不必从零登记：

- `assets/default-libraries/default-component-library.yaml` - 约 50 个核心组件（typography/control/data/chart/overlay/feedback/layout/nav/form 九大类）
- `assets/default-libraries/default-pattern-library.yaml` - 12 个常用 Pattern
- `assets/default-libraries/high-risk-component-list.yaml` - 必须 POC -> APPROVED 的高风险能力清单

项目可在自己的 registry 中增删覆盖。一个语义 ID 可对应多个实现（`implementations[]`，按 context：default/readonly/form/grid_row/grid_cell/...）。

## 禁止自造组件门禁（fail-closed）

"先设计组件 -> 再取组件 -> 禁止自造" 是硬门禁，三处独立 fail-closed：

1. **COMPONENT-GAP 编译器** `compile_frontend_component_gaps.py`：Screen Blueprint 的 `region.component` 引用了不在 Component/Pattern Registry 的能力时，自动生成 `COMPONENT-GAP` 记录并入 `component-selection-register.component_gaps`。AI 不得自造组件，只能创建 gap 记录等设计系统补齐。
2. **契约校验** `validate_frontend_delivery.py` 的 `validate_project`：跨文档检查 Screen Blueprint 引用的每个 component 必须在 registry 中登记（`no_unregistered_component_usage`）。
3. **P2 实施授权** `manage_frontend_lifecycle._authorize_v3`：授权实施前校验 scope 内所有引用组件已登记、高风险组件已 APPROVED、无 `blocked` 状态的 gap。

高风险组件（可编辑表格/图表/富文本/代码编辑器/文件上传/PDF/日期/树）必须走 `UNASSESSED -> REQUIREMENTS_DEFINED -> CANDIDATE -> POC_REQUIRED -> POC_PASSED -> APPROVED`。

## 第三方直接 import 扫描

`scan_unauthorized_vendor_usage.py` 扫描业务目录（`src/features/**`、`src/pages/**`、`src/views/**`）是否直接 import 高风险第三方库（ag-grid/echarts/monaco/element-plus/ant-design-vue）。命中即违规——业务页面必须通过 adapter_dir 的封装组件（`Master*`）引用，禁止直接 import 第三方底层库。adapter_dir 自身豁免。

## 第三方组件接入规则

每引入一个第三方组件（AG Grid / ECharts / Monaco / 富文本 / 日期 / 文件上传 / PDF 等），都必须写适配规则：

- 使用版本、使用场景、Theme 模式与入口
- Token 映射、表格密度、字体颜色
- Checkbox / Input / Header / Cell Renderer / 编辑状态 / 校验状态 / 加载空状态
- 禁止直接覆盖的内部 class、允许的 CSS 扩展点、升级策略、测试与截图

业务页面 MUST NOT 直接 import 底层第三方组件，只能通过项目适配组件（如 `MasterEditableGrid`）。只允许适配目录（如 `src/shared/grid/`）引用底层库。高风险第三方组件的选型/POC/APPROVED 状态记录在 `component-selection-register.yaml`。

## Design System 所有权

业务页面可以组合组件，但不能改写基础组件视觉。页面确实需要差异时：提出 Variant -> 更新注册表 -> 更新组件实现 -> 更新 Storybook -> 所有使用者共同获得新能力；而不是 `.page-a .app-checkbox { ... }` 页面局部覆盖。

## 例外机制

规范永远会出现例外，但例外必须被登记：发现例外 -> 说明原因 -> 确定范围 -> 指定负责人 -> 设置到期时间 -> 决定加入标准或后续清除。建议 `frontend-exception-register.yaml` + `technical-debt-register.yaml`。未登记的例外视为违规。

## 迁移闭环

替换/迁移任务不能只写"新增完成"，必须定义"完成"：

- 旧组件零引用、旧 CSS 零引用、旧 Renderer/列配置/选择状态零引用
- 所有目标页面使用统一实现、统一主题参数
- 截图和交互测试通过

建议每个迁移有 Planned / Actual / Legacy Remaining / Removal Criteria / Verification。**迁移闭环，而不是新增完成。**

## 静态扫描

注册表/规则建立后，必须有自动检查，否则规范变摆设。至少检查：

- 业务目录中的原生控件（`<input type="checkbox">` 等）
- 未登记组件、重复/近似组件
- 硬编码颜色、页面级 `ag-*` 覆盖、重复 class
- `!important`、遗留旧组件引用、跨目录深层导入、循环依赖

熵增指标（同语义组件数、页面局部 CSS 覆盖数、`!important` 数、未登记组件数、废弃引用数等）应定期扫描并跟踪趋势。

## AI 禁止项

- 发现没有合适组件就自行创造"看起来不错"的组件（应创建 COMPONENT-GAP）
- 发现样式不生效就增加 `!important` 或加深选择器权重
- 发现布局困难就绝对定位
- 为一个功能安装新库
- 直接使用第三方底层组件（不经适配层）
- 只增加新实现而不删除旧实现（迁移不闭环）
- 在业务页面新建全局 class 覆盖基础组件
- 任意追加全局样式文件、跳过唯一入口

## 与现有 hard-spec 协议的关系（避免重复）

universal frontend-hard-spec 已部分覆盖：协议 26（样式边界/Ghost Token/z-index/`!important`）、21（Design System Owner）、24（搜索已有组件/不跨目录引用）、22（第三方适配 ThirdPartyAdapters）、09（依赖方向/Shared 准入）、06（删除前 deprecated+零引用）。本 skill 不重写这些协议正文，而是建立项目侧事实源（样式入口、组件注册表、第三方接入清单、例外台账、迁移台账、熵增基线）并把 protocol MUST/MUST NOT 接入静态扫描与阶段门禁。框架相关细节（具体目录名、scoped 写法、具体库选型）走项目 overlay，不在 universal 协议。

## 执行流程

1. **盘点**：列出全部样式入口（main.ts import / App.vue style / 非 scoped style / scoped style / `:deep()` / `!important` / 行内 style / CSS Modules / AG Grid theme 配置），输出 `style-source-inventory.md`
2. **组件考古**：按语义家族（不按 class 名）盘点现有实现，分类正式/遗留/待统一
3. **确定唯一实现**：每个家族确定正式实现，其余进入迁移清单
4. **冻结扩散**：整改期间禁止新增原生控件/局部 class/第二种厂商主题/`!important`/新重复组件
5. **建立事实源**：样式入口、tokens、component-selection-register、vendor 接入清单、例外台账、迁移台账、熵增基线
6. **接入门禁**：把 protocol MUST/MUST NOT + 事实源接入静态扫描与 frontend-planner 阶段门禁

## 输出契约（pomaster 集成）

本 skill 每次调用产出至：

`outputs/skill-invocations/<YYYYMMDD-HHMMSS>-foundation-governance/`

包含：

- `report.md` - 主报告（Markdown），承载样式与组件考古结果、六层基础治理盘点、每层的 ✅/⚠️/❌ 状态、补齐建议与事实源模板（style-source-inventory、vendor 接入清单、例外台账、迁移台账、熵增基线）
- `summary.html` - 面向人类的最终汇报（HTML），把六层治理状态渲染为可视化仪表盘或评分表
- `artifacts/`（可选）- 若生成了目录树快照、样式入口清单、组件家族分类表等辅助资料，放此目录

**说明**：
- 本 skill 是**纯 prompt**，不带脚本；主 agent 在生成完中文 Markdown 报告后，自行渲染一份 HTML 汇总
- 事实源模板的**完整正文**归入 `report.md`；`summary.html` 只做摘要（每层得分 + 关键发现 + 补齐建议链接回 `report.md`）
- 产出的项目侧事实源（如 `style-source-inventory.md`、vendor 接入清单）由主 agent 与用户确认后落到项目 overlay 目录，不写入 managed `.trellis/spec/frontend/*.md` baseline

---

> 作者：Paco | 版本：1.0.0 | 创建于 2026-07-30 | 依据：doc/log-20260730.md Q1 + Q4
