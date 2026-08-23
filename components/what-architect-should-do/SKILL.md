---
name: what-architect-should-do
description: "Route architecture-audit and framework-selection sub-skills for enterprise Web delivery. Use when the user requests repo structure review, framework/library selection, ADR authoring, or pre-development technical assessment scoped to architectural boundaries. This role owns no `outputs/**` write authority; it exposes a curated sub-skill catalog for main-agent-mediated invocation."
---

# What Architect Should Do

架构师 role component。承接**开发前的架构判断类工作**：仓库结构审查、框架/技术栈选型、技术评估、ADR 起草——这些工作发生在 BP 蓝图与前端 Prepare 之间，属于"技术上要不要接、怎么接"的判断层。

本 component **不持有 `outputs/**` 写权限**，也不改 `.trellis/spec/**`。它维护 `skills/` 子目录作为 sub-skill 目录，供主 agent 在意图路由命中时按需读取。

## SOP 节点归属

- **主责节点**：N0（仓库审计 / 需求审查）、N3（前端准备中的架构选型子步）
- **关联横向切面**：无（不承担 X-DBG / X-EXT / X-META / X-REF）

## Sub-skill 索引

- **`check-project-structure`** — 用"十轴模型"对一个仓库做整体结构合理性审查。适合冷启动或接手陌生仓库时先跑一次。路径：[`skills/check-project-structure/SKILL.md`](skills/check-project-structure/SKILL.md)

- **`foundation-governance`** - 正式开发前建立前端基础治理层（CSS 生效模型、唯一全局样式入口与加载顺序、scoped/global/module 边界、class 命名、第三方接入规则、Design System 所有权、例外机制、迁移闭环、静态扫描、AI 禁止项）。N3。路径：[`skills/foundation-governance/SKILL.md`](skills/foundation-governance/SKILL.md)
- **`frontend-planner`** - 前端 4 阶段（蓝图/UIUX/开发/治理）门禁编排者，提供进入 check 清单 + 通过/阻断语义 + 如何满足，并说明阻断 hook 读什么、何时阻断。N3。路径：[`skills/frontend-planner/SKILL.md`](skills/frontend-planner/SKILL.md)
- **`architecture-advisor`** - 组件能力选型强制 7 步（能力盘点->家族->高风险选型->POC->注册表->Vendor Adapter->页面开发准入）+ Component Architecture Gate，产出 `COMPONENT_ARCHITECTURE_READY` / `PAGE_DEVELOPMENT_BLOCKED`。N3。路径：[`skills/architecture-advisor/SKILL.md`](skills/architecture-advisor/SKILL.md)
- **`entropy-audit`** - 前端熵增持续审计--18 项指标（未登记组件/同语义组件/`!important`/原生控件/死代码/多套状态库等）+ 趋势基线 + 阈值降级 `FRONTEND_GOVERNANCE_DEGRADED`；是 `frontend-planner` 阶段 4 熵增审计 scan 的执行引擎。N3。路径：[`skills/entropy-audit/SKILL.md`](skills/entropy-audit/SKILL.md)

## 架构基线（Authority Map + Stack Baseline）

本 component 维护两个治理事实源的 schema 与校验器（PRD 能力域 C；schema 在 PoMaster、值文件在消费项目 `outputs/frontend/10_planned/`，opt-in by 文件存在——不建则一切相关门禁静默，删除即回滚）：

- **authority-map.yaml**（F3）：每类治理事实 `{fact_type, owner_lane, source_pattern}`——谁有权定义什么。`--proposal` 越权检查：actor lane 与 fact_type owner 不匹配 → error 并指引走 ACR（PR-6）或由 owner lane 提交。
- **stack-baseline.yaml**（F4）：`{capability_id, technology, version_constraint?, owner_lane, status, assumptions[], revisit_triggers[]}`——版本化技术栈基线；status 用架构对象状态机（PROPOSED/CURRENT/CHALLENGED/MIGRATING/DEPRECATED/RETIRED）；同 capability 多 technology = blocker（S3）。`scan_unauthorized_vendor_usage.py` 在该文件存在时升级为 capability 归属校验。

统一入口：`python scripts/validate_architecture_baseline.py --project-root <项目根> [--scaffold --confirm]`（校验只读永不写盘；scaffold 生成 TODO 骨架、已存在文件永不覆盖）。schema 见 `references/schemas/`。

## 使用协议

1. 用户描述需求 → 主 agent 跑 `python scripts/router.py --intent "<用户原话>"`
2. router 若返回 `owner_component: what-architect-should-do`，主 agent 读**本 SKILL.md** 获取 role 上下文
3. 定位到 `recommended_skills[]` 里的具体 sub-skill，打开该 sub-skill 的 `SKILL.md`（中文原生），按 sub-skill 自己的 workflow 执行
4. **不主动执行 sub-skill 内 scripts**：与用户确认后由主 agent 显式调用
5. **产出统一落到 `outputs/skill-invocations/<t>-<skill-id>/`**：至少含 `report.md`（主报告）与 `summary.html`（面向人类的最终汇报）。目录规范见 [`references/skill-catalog-contract.md`](../../references/skill-catalog-contract.md)。

## 边界

- 不占任何 `outputs/**` 写权限（`active_roots: []`）
- 不写 `.trellis/spec/**`（那是 `frontend-hard-spec` + native `trellis-update-spec` 的权限）
- 不生成 BP 蓝图（那是 `what-bp-should-do` 的权限）
- 不生成前端实施 brief 或 Anatomy（那是 `what-frontend-coding-should-do` 的权限）
- 与 `frontend-hard-spec` 的关系：本 role 处理"选什么架构、目录怎么摆"；hard-spec 处理"代码怎么写"

## 组件回执

按 pomaster 契约返回 `load_state: loaded` + `decision: no_relevant_impact | changed | already_current | blocked`。本 role 本 PR 无实际写入行为，正常情况下返回 `no_relevant_impact`。

## 参考

- [`../../references/sop-node-map.md`](../../references/sop-node-map.md) — 9 纵向节点 + 4 横向切面定义
- [`../../references/skill-catalog-contract.md`](../../references/skill-catalog-contract.md) — sub-skill 挂载规范
- [`../../references/skill-index.md`](../../references/skill-index.md) — 全量 skill 索引（router 数据源）
