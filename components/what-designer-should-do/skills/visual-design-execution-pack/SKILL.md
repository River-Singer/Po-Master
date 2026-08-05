---
name: visual-design-execution-pack
description: Extract the UX Surface layer from a prototype into a machine-readable visual spec and a token contract. Use when a project's design baseline is prototype-derived and the surface layer (colors, typography, spacing, radius, shadow, elevation, motion, breakpoints) must be lifted from a prototype into the project's design-token source of truth, or when deciding whether to adopt a prototype's styling at all.
---

# 原型到表现层提取（Visual Design Execution Pack）

## 概述

本 skill 是 **UX 五层模型第 5 层（表现层 / Surface）** 的提取 SOP：把原型图的视觉系统读成 `prototype-visual-spec.yaml`，并让提取值进入项目的 **Token 唯一事实源**，而不是散落进页面级 CSS。

**为什么表现层要单独一个 skill**：原型同时携带两类信息——UX 内容（有什么/怎么组织/放在哪）和视觉表现（长什么样）。这两类的采纳决策是**独立**的：项目可能必须完整实现原型的 UX 内容，却完全不想照搬它的配色与字体（例如已有品牌规范或设计系统）。把表现层拆成独立产出物，"不照搬样式"就从一个隐性习惯变成一个显式、可审计的决策，且不会顺带丢掉原型的 UX 内容。

**边界（严格）**：

- 本 skill **不产出** UX 内容层。范围层+结构层+框架层归 `prototype-ux-content-spec.yaml`，由 `what-frontend-coding-should-do` 治理。
- 本 skill **不持有 `outputs/**` 写权限**（designer role `active_roots: []`）。它给出 SOP 与判据；`outputs/frontend/10_planned/prototype-visual-spec.yaml` 由主 agent 落盘，走 frontend component 的输出路径策略。
- 本 skill **不定义**"设计系统与主题在代码里怎么表达"——那是 universal hard-spec `21-design-system-protocol` / `22-theme-protocol` / `26-style-layout-protocol` / `41-design-handoff-protocol` 的职责。本 skill 只负责"从原型产出到 tokens 的提取过程"。

## 调用方式

**必须显式调用，禁止隐式触发。**

- 仅当用户显式要求"原型提取样式""表现层提取""原型到 tokens""视觉规范提取""design tokens 提取"等时触发
- AI 不得在未被要求的情况下自动执行此 skill
- 开始执行时必须向用户宣布："正在使用 visual-design-execution-pack 技能进行原型表现层提取"

## 前置条件

1. 项目已确认设计基线为原型来源：`style-ownership-registry.yaml` 的 `design_baseline.baseline_source == "prototype-derived"`，且 `status == "confirmed"`。
   确认命令：`manage_frontend_lifecycle.py confirm-design --source prototype-derived --source-ref <原型路径>`
2. 项目已声明 Token 链：`token_source`（机器可读事实源，如 `src/styles/tokens.json`）、`token_entry`（生成目标，如 `src/styles/tokens.css`）、`token_generation_command`（如 `pnpm run tokens:build`）。
3. 骨架已生成：`compile_frontend_prototype_extraction.py --scaffold --confirm`（不会覆盖已存在的人工成果）。

若 `baseline_source` 不是 `prototype-derived`，**本 skill 不适用**——没有原型可提取，表现层由项目自己的基线（skill-derived / framework-default / design-system 等）决定。

## 第一步（也是最重要的一步）：决定 `style_adoption`

在提取任何数值之前，先和用户拍定一个枚举值。这是本 skill 唯一不可省略的决策：

| 取值 | 含义 | 何时选它 | 后续义务 |
|---|---|---|---|
| `copy` | 采纳原型视觉系统作为项目 token 值 | 原型即视觉权威（设计师产出、无既有设计系统） | 提取全部 8 类 token，写入 `token_source`，`written_to_source: true` |
| `adapt` | 以原型为起点，与既有设计系统/品牌约束调和 | 有既有 token 体系但原型带来新语义 | 逐 token 标 `adopted` / `adapted_value`，差异记入 `rejected_visuals`，必填 `adoption_rationale` |
| `reference-only` | **完全不采纳**原型视觉，项目保留自己的基线 | 已有品牌规范/设计系统，原型只作交互参考 | 必填 `adoption_rationale`；`visual_tokens` 可为空；UX 内容层仍全额生效 |

**关键点**：选 `reference-only` 是完全正当的，但它必须被写下来并给出理由。门禁强制 `adoption_rationale` 非空，正是为了让"我们选了自己的视觉"与"我们无视了原型"在评审中不可混淆。

## 提取 8 类 token（`copy` / `adapt` 时）

按 `21-design-system-protocol` 的 token 分类逐类提取，写入 `visual_tokens`：

| 类别 | 提取内容 | 常见陷阱 |
|---|---|---|
| `color` | 品牌色、语义色（成功/警告/危险/信息）、中性色阶、文本/背景/边框色 | 原型常有十几个近似灰；应收敛成色阶而非逐个建 token |
| `typography` | 字族、字号阶、字重、行高、字间距 | 原型字号常不成阶；需归入 scale 再命名 |
| `spacing` | 间距阶（4/8 基数）、区域内外边距 | 逐像素照抄会产出几十个一次性 token |
| `radius` | 圆角阶 | — |
| `shadow` | 阴影层级 | 与 `elevation` 混用；二者要么合并要么明确分工 |
| `elevation` | 层级/z-index 语义层 | 原型不表达 z-index，需按 `26-style-layout-protocol` 补 |
| `motion` | 时长、缓动曲线 | 静态原型通常完全不含；标注为"原型未表达"而非编造 |
| `breakpoint` | 断点值 | 原型常只有一个宽度；需与 `browser-device-matrix` 对齐 |

**命名规则（强制）**：用语义名而非字面名——`color.brand.primary` 而不是 `color.blue600`。语义命名是 `style_adoption` 日后可变更（换主题、换品牌）而不必重命名全部引用的前提。

**原型未表达的类别**：不要编造。留空并在 `extraction_notes` 记录"原型未表达 motion/breakpoint"，由项目按协议默认值补齐。这与 UX 内容层的 `missed_aspects_checklist` 是同一个原则：原型的沉默不能变成实现的沉默，但也不能变成 AI 的臆造。

## 组件视觉处理

对每个在原型中有明确外观的已注册组件，写一条 `component_visual_treatment`：

- `component_id` 必须是 `component-registry` 中的已注册组件（禁止自造组件——原型画了什么都不改变这条规则；无匹配组件走 `COMPONENT-GAP`）
- `token_refs` 指向 `visual_tokens` 的语义名，不写字面值
- `owner_scope` 声明这份外观归 `style-ownership-registry` 的哪一层：`shared-component` / `vendor-adapter` 等

**硬性约束**：组件外观必须落在其归属层。把共享组件的外观改成页面级覆盖（page-local override）是 `26-style-layout-protocol` 明令禁止的漂移模式，`scan_css_violations.py` 会扫出来。

## Token 落地链路

`copy` / `adapt` 时，提取值必须走完整链路：

```text
原型 → visual_tokens（记录提取） → token_source（写入事实源） → token_generation_command（生成） → token_entry（CSS 变量）
```

- 填 `token_chain_ref` 的三个字段，值必须与 `style-ownership-registry` 完全一致（门禁逐字段比对）
- 实际写入 `token_source` 后置 `written_to_source: true`
- **禁止**：把提取值直接写进 `token_entry`（手改生成物）或页面 CSS。`compile_frontend_tokens.py` 会因 `token_source` 比 `token_entry` 新而阻断，`scan_css_violations.py` 会扫出硬编码色值/像素

## 执行步骤

1. 读 `style-ownership-registry.yaml`，确认 `baseline_source == prototype-derived` 且 Token 链已声明
2. 与用户拍定 `style_adoption`（见上表），记录 `adoption_rationale`
3. `reference-only` → 跳到步骤 7；`copy` / `adapt` → 继续
4. 按 8 类逐项提取 `visual_tokens`，语义命名，未表达类别留空并记 `extraction_notes`
5. 写 `component_visual_treatment`，绑定已注册组件与 `owner_scope`
6. 把 token 值写入项目 `token_source`，跑 `token_generation_command`，置 `written_to_source: true`
7. 主 agent 落盘 `outputs/frontend/10_planned/prototype-visual-spec.yaml`
8. 校验：`compile_frontend_prototype_extraction.py --check`（与 UX 内容层一并校验）
9. 两份产出物齐全且通过后，P2 `authorize` 才会放行

## 与其他 skill / 协议的关系

- `what-frontend-coding-should-do`：治理两份原型提取产出物的 schema、编译器与门禁；本 skill 只提供表现层的提取方法
- `foundation-governance`（architect）：建立样式所有权矩阵与 Token 事实源；本 skill 在其之上做原型提取
- `entropy-audit`（architect）：事后审计硬编码色值/`!important`/页面覆盖公共组件等熵增；本 skill 在事前避免它们产生
- universal hard-spec `21` / `22` / `26` / `41`：规定 token 与主题在代码中如何表达；本 skill 产出喂给它们
- 同 role 的 `brand-guidelines` / `frontend-design` / `theme-factory`（尚未挂入）：与本 skill 有重叠，去重待 PR-3 依真实使用日志拍板

## 输出契约（pomaster 集成）

本 skill 每次调用产出至：

`outputs/skill-invocations/<YYYYMMDD-HHMMSS>-visual-design-execution-pack/`

包含：

- `report.md` - 主报告（Markdown），承载 `style_adoption` 决策与理由、8 类 token 提取明细（语义名/原型值/是否采纳/调和值）、组件视觉处理表、原型未表达类别清单、Token 落地链路状态
- `summary.html` - 面向人类的最终汇报（HTML），渲染色板/字阶/间距阶的可视化预览，便于人眼比对原型与提取结果
- `artifacts/`（可选）- 原型截图引用、色值取样明细、待写入 `token_source` 的 JSON 片段

**说明**：

- 本 skill 是**纯 prompt**，不带脚本。校验由 frontend component 的 `compile_frontend_prototype_extraction.py` 承担，避免同一门禁两处实现产生漂移
- 业务产出物 `prototype-visual-spec.yaml` 由**主 agent** 写入 `outputs/frontend/10_planned/`（designer role 无 `outputs/**` 写权限）；本目录只放本次调用的报告与过程材料
- 本 skill 不写 `.trellis/spec/**`，不参与 `governance_sync.py`

---

> 版本：1.0.0 | 创建于 2026-08-05 | 依据：UX 五层模型（Jesse James Garrett, The Elements of User Experience）第 5 层 + outputs/archive/discussions/log-20260731.md §4（有原型图时怎么做）+ universal hard-spec 21/22/26/41
