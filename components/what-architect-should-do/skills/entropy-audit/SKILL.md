---
name: entropy-audit
description: Frontend entropy continuous audit - the 18-metric entropy program (unregistered/duplicate components, native-control violations, hardcoded colors, !important count, page-overrides-base, direct vendor imports in business pages, circular/deep imports, shared business code, oversized components, duplicate HTTP clients/state libraries, unconfirmed mock fields, dead references, unexpired exceptions, duplicate query keys, uncleared timers/listeners) with trend baseline and FRONTEND_GOVERNANCE_DEGRADED threshold. Use when auditing long-term frontend architecture drift, before authorizing growth in a mature codebase, or when the planner governance stage needs an entropy scan.
---

# 前端熵增审计（Entropy Audit）

## 概述

前端熵增审计是**定期持续审计程序**：统计 18 项前端熵增指标，与基线对比跟踪趋势，阈值超限产出 `FRONTEND_GOVERNANCE_DEGRADED`。它是 `frontend-planner` 阶段 4（前端治理）"定期熵增审计 scan"的执行引擎，也是 `foundation-governance` 建立的"静态扫描 + 指标基线"从概念变成可执行程序的一环。

**为什么需要这个 skill**：AI Coding 时代的前端架构熵增是**系统性长期风险**，不是单次 bug。AI 会看到多个可行方案并分别使用（原生 HTML / 自定义 CSS / scoped 样式 / UI 组件库 / 第三方内部组件 / 页面局部覆盖 / 行内样式），随时间累积成"同语义多实现、未登记组件、!important 战争、死代码、多套状态库"等技术债。人类开发者凭经验可短期保持一致，但 AI 会在四阶段（蓝图/UIUX/开发/治理）持续放大熵增。只有**定期量化审计 + 趋势跟踪**能在崩盘前发现。

**与现有治理的关系（前置/wrap，不重定义）**：
- 复用 `foundation-governance` 建立的项目侧事实源（样式入口、`component-selection-register`、vendor 接入清单、例外台账、迁移台账、熵增基线）。foundation 建立"指标该测什么、基线在哪"，本 skill 把"如何测、如何比趋势"展开成审计程序。
- 复用 `frontend-planner` 阶段 4 的熵增审计 check 项。planner 列了"同语义组件数 / 页面局部 CSS 覆盖数 / !important 数 / 未登记组件数 / 废弃引用数 等指标趋势"作为门禁，本 skill 是其执行引擎。
- 复用 universal hard-spec 协议：09（循环依赖 MUST 机器查）、26（!important / z-index / Ghost Token）、24（未登记组件 search-before-create）、06（删除前 deprecated+零引用）、10（漂移检测 SHOULD）。本 skill 不重写协议，而是把协议 MUST/MUST NOT 接入指标采集。

## 调用方式

**必须显式调用，禁止隐式触发。**

- 仅通过用户显式要求"熵增审计""前端熵增""架构漂移扫描""治理降级""entropy audit""定期审计"等时触发
- AI 不得在未被要求的情况下自动执行此 skill
- 开始执行时必须向用户宣布："正在使用 entropy-audit 技能进行前端熵增审计"

## 何时使用

- 前端治理阶段（`frontend-planner` 阶段 4）的定期熵增审计 scan
- 接手既有项目，做"技术债考古 + 量化基线"
- closeout 前的治理健康度检查
- 重大变更后对比熵增趋势（新增 feature 前后指标是否劣化）
- `foundation-governance` 建立基础治理后，首次确立熵增基线

## 18 项熵增指标

定期统计以下 18 项（log-3 §32），每项采集"当前值 + 基线值 + 趋势（上升/持平/下降）"：

| # | 指标 | 对应风险域 / 协议 |
|---|---|---|
| 1 | 未登记组件数量 | row 3 注册表 / 协议 24 |
| 2 | 相同语义组件数量 | row 2 重复实现 / 协议 24 |
| 3 | 原生控件违规数量 | row 7 静态扫描 / 协议 23 |
| 4 | 硬编码颜色数量 | row 1 Token / 协议 26 |
| 5 | !important 数量 | row 2 权重战争 / 协议 26 |
| 6 | 页面覆盖公共组件数量 | row 2 Design System / 协议 21 |
| 7 | 业务页面直接引用 Vendor 数量 | row 5 第三方直用 / 协议 22/09 |
| 8 | 循环依赖数量 | row 7 / 协议 09 MUST |
| 9 | 深层导入数量 | row 7 目录漂移 / 协议 09 |
| 10 | Shared 业务代码数量 | row 20 Shared 准入 / 协议 09 MUST |
| 11 | 巨型组件数量 | row 20 巨型组件阈值（LOC）|
| 12 | 多套 HTTP Client 数量 | row 14 依赖准入 / 协议 11 MUST |
| 13 | 多套状态库数量 | row 9 状态归属 / 协议 18 |
| 14 | 未确认 Mock 字段数量 | row 12 Mock 契约 / 协议 35 |
| 15 | 废弃代码引用数量 | row 6/15 死代码 / 协议 06/11 |
| 16 | 无到期时间例外数量 | row 2 例外机制 / foundation-governance |
| 17 | 重复 Query Key 数量 | row 9 server state / 协议 18 |
| 18 | 未清理 Timer 和 Listener 数量 | row 18 生命周期释放 / 协议 42/18 MUST |

## 阈值与降级判定

每项指标设阈值（基线确立时与用户商定，如"!important 数量 > 基线 × 1.2"或绝对阈值）。任一阈值超限：

```text
FRONTEND_GOVERNANCE_DEGRADED
```

降级判定阻断 `frontend-planner` 阶段 4 的 closeout（治理不健康不得 P7），并触发治理整改（而非放任累积）。

## 审计流程

1. **确立/读取基线**：首次运行时，以当前快照为基线写入 `entropy-baseline.yaml`（项目 overlay，非 managed baseline）；后续运行读取基线对比
2. **采集 18 指标**：按指标定义扫描代码 + 读 `component-selection-register` / `vendor-adapter-registry` / 迁移台账 / 例外台账等事实源
3. **趋势对比**：每项对比基线，标注上升/持平/下降
4. **阈值判定**：超限项 -> `FRONTEND_GOVERNANCE_DEGRADED`，列出具体超限指标 + 数值 + 阈值
5. **整改建议**：每项超限给出根因 + 整改指引（指向对应协议 / 事实源 / `foundation-governance` 的 AI 禁止项）
6. **趋势报告**：多期对比，识别"持续上升"的指标（即使未超阈，趋势恶化也预警）

## 与现有 hard-spec 协议的关系（避免重复）

universal frontend-hard-spec 协议 09（循环依赖 MUST 机器查）、26（!important / z-index / Ghost Token MUST）、24（search-before-create MUST）、06（删除前 deprecated+零引用 MUST）、10（漂移检测 SHOULD）、42/18（资源清理 MUST）已定义单项规则。本 skill 不重写这些协议正文，而是把分散的规则聚合成 18 指标的**定期审计程序 + 趋势基线**。`10 漂移检测 SHOULD->MUST`、`42 资源注册表 SHOULD->MUST`、补源码死代码扫描 MUST 属 strengthen-protocol，留独立任务（v3 snapshot batch 1 后）。

## 执行流程

1. 读 `foundation-governance` 建立的事实源 + 项目 overlay 的 `entropy-baseline.yaml`（首次则建立）
2. 采集 18 指标当前值
3. 与基线对比，标注趋势
4. 阈值判定 -> `FRONTEND_GOVERNANCE_DEGRADED` 或 `GOVERNANCE_HEALTHY`
5. 超限项给根因 + 整改指引
6. 输出审计报告 + 更新趋势记录

## 输出契约（pomaster 集成）

本 skill 每次调用产出至：

`outputs/skill-invocations/<YYYYMMDD-HHMMSS>-entropy-audit/`

包含：

- `report.md` - 主报告（Markdown），承载 18 项指标的当前值/基线值/趋势/阈值/超限状态、降级判定（`FRONTEND_GOVERNANCE_DEGRADED` / `GOVERNANCE_HEALTHY`）、每项超限的根因与整改指引
- `summary.html` - 面向人类的最终汇报（HTML），把 18 指标趋势渲染为可视化仪表盘或趋势图
- `artifacts/`（可选）- 若生成了指标采集明细、趋势历史（多期对比）等辅助资料，放此目录

**说明**：
- 本 skill 当前是**纯 prompt**，不带脚本；主 agent 按指标定义手动执行扫描（读事实源 + 代码扫描），生成中文 Markdown 报告后自行渲染 HTML 汇总
- **可执行的扫描器脚本（`scripts/entropy_scan.py`）为后续独立任务**：会引入 `controlled_children` + 树哈希 + 测试负担，且扫描规则需读协议 MUST（与 v3 snapshot batch 1 耦合），故 defer。当前纯 prompt 版本已可用，避免声明与实现漂移
- 熵增基线 `entropy-baseline.yaml` 由主 agent 与用户确认后落到项目 overlay 目录，不写入 managed `.trellis/spec/frontend/*.md` baseline

---

> 作者：Paco | 版本：1.0.0 | 创建于 2026-07-30 | 依据：doc/log-20260730-3.md §32（前端熵增持续审计）+ log-20260730.md Q4 + 父任务 07-30-frontend-governance-gap-triage 分流表（row 16 -> new-skill，top gap #1）
