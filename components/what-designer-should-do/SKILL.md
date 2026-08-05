---
name: what-designer-should-do
description: "Route visual-design and design-handoff sub-skills for enterprise Web delivery. Use when the user requests prototype-to-tokens extraction, surface-layer extraction from a prototype, brand/visual guidelines, design system tokens, theme factories, or canvas-based static design. This role owns no `outputs/**` write authority; it exposes a curated sub-skill catalog for main-agent-mediated invocation."
---

# What Designer Should Do

视觉与设计交接 role component。承接**开发前的视觉设计与 handoff 类工作**：原型到设计变量（tokens）提取、品牌规范、主题工厂、静态视觉资产生成——这些工作发生在 BP 蓝图确定后、前端 Prepare 期间的**并行泳道**（与架构选型并行）。

本 component **不持有 `outputs/**` 写权限**，也不改 `.trellis/spec/**`。它维护 `skills/` 子目录作为 sub-skill 目录，当前已挂入 1 个 skill；其余视觉 skill 待后续 PR。

## SOP 节点归属

- **主责节点**：N2（视觉设计与 Handoff，与 N3 前端准备并行）
- **关联横向切面**：无

## Sub-skill 索引

已挂入：

- `visual-design-execution-pack` — 原型 → 表现层提取（UX 五层第 5 层）。先拍定 `style_adoption`（copy / adapt / reference-only），再按 8 类 token 语义化提取并落入项目 Token 唯一事实源，产出 `prototype-visual-spec.yaml`。仅在 `design_baseline.baseline_source == prototype-derived` 时适用。

后续 PR 计划挂入：

- `brand-guidelines` — 品牌视觉规范
- `canvas-design` — Canvas 交互层设计
- `frontend-design` — 通用前端布局/视觉规范
- `theme-factory` — 主题应用工厂
- `algorithmic-art` — 生成艺术（可作为 N7 交付物的横跨候选）

**去重待决策**（基于真实使用日志拍板）：前 4 个都涉及"给 UI 施加 token/主题"，抽象层次差异大：`visual-design-execution-pack` 最工程化、`brand-guidelines` 最规范、`frontend-design` 最通用、`theme-factory` 最应用。

## 使用协议

1. 用户描述需求 → 主 agent 跑 `python scripts/router.py --intent "<用户原话>"`
2. router 若返回 `owner_component: what-designer-should-do`，主 agent 读**本 SKILL.md** 获取 role 上下文
3. 定位到 `recommended_skills[]` 里的具体 sub-skill；未命中则回退到主 agent 自读 `references/skill-index.md`
4. **不主动执行 sub-skill 内 scripts**

## 边界

- 不占任何 `outputs/**` 写权限（`active_roots: []`）。`visual-design-execution-pack` 的业务产出物 `prototype-visual-spec.yaml` 由**主 agent** 写入 `outputs/frontend/10_planned/`，走 `what-frontend-coding-should-do` 的输出路径策略
- 不生成 UI/UX 功能规格（那是 `what-frontend-coding-should-do` 的权限——`08_uiux-functional-spec.yaml`）
- 不生成 UX 内容层（范围层+结构层+框架层）提取物——那是 `prototype-ux-content-spec.yaml`，同归 `what-frontend-coding-should-do` 治理。本 role 只负责表现层
- 与 `frontend-hard-spec` 21-design-system-protocol、22-theme-protocol、41-design-handoff-protocol 的关系：hard-spec 规定"设计系统与主题在代码里怎么表达"；designer 提供"从 handoff 产出到 tokens/主题的 SOP"

## 组件回执

按 pomaster 契约返回 `load_state: loaded` + 实际 `decision`（无相关 sub-skill 触发时为 `no_relevant_impact`）。

## 参考

- [`../../references/sop-node-map.md`](../../references/sop-node-map.md)
- [`../../references/skill-catalog-contract.md`](../../references/skill-catalog-contract.md)
- [`../../references/skill-index.md`](../../references/skill-index.md)
