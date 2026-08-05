---
name: frontend-planner
description: Frontend lifecycle stage-gate planner - the 4-stage gate checklists (Blueprint/UIUX/Development/Governance) with pass/block semantics, how to satisfy each gate, and the relationship to the blocking planner-gate hook. Use when planning a frontend feature, before authorizing page development, or when the planner gate blocks a task start or trellis-implement dispatch.
---

# 前端规划员（Frontend Planner）

## 概述

前端规划员是前端生命周期的**阶段门禁编排者**：把"蓝图 -> UIUX 设计 -> 前端开发 -> 前端治理"每个阶段都配上进入 check 清单 + 通过/阻断语义，全部 check 通过才允许进入下一阶段。约束力来自一个 **HOOK**（自动触发、可阻断），本 skill 是其 companion 文档——提供人类可读的 check 清单与"如何满足"指引，并说明 hook 读什么、何时阻断。

**与现有工作流的关系（前置/wrap，不重定义）**：前端工作流已有 P0–P7 门禁 + 四轨生命周期 + `07_readiness.yaml` 准入 + 九维技术审计（`03_technical-assessment`）+ `11_predevelopment-confirmation` + P2 `authorize` 转换。这些是 **locked v3 产物**，规划员必须 wrap 不能重定义。规划员补的是阶段间"共享核验全过"的编排视角，以及一个真正阻断的门禁 hook。

## 调用方式

**必须显式调用，禁止隐式触发。**

- 仅通过用户显式要求"前端规划""阶段门禁""planner gate""进入开发前检查"等时触发
- AI 不得在未被要求的情况下自动执行此 skill
- 开始执行时必须向用户宣布："正在使用 frontend-planner 技能进行前端阶段门禁编排"

## 四阶段门禁表

| 阶段 | 复用现有门禁 | 规划员补的缺门禁 | 事实源/协议挂钩 |
|---|---|---|---|
| 蓝图（N1 BP） | BP publish gate | Product Gate（价值/优先级/里程碑） | `bp-blueprint.yaml` |
| UIUX 设计（N2/N3） | P1 readiness `07_readiness` | 视觉验收 gate（与 functional spec 分离） | `08_uiux-functional-spec` + 视觉 token |
| 前端开发（N3->N4） | P2 `authorize` | **组件选型/POC gate（P1↔P2）+ 规划员 hook 阻断 N4 entry** | `component-selection-register` + 能力盘点 + POC 报告 |
| 前端治理（N5–N8） | P4/P5/P7 + `audit-spec-intrusion` | 定期熵增审计 scan | 熵增指标 + `06_drift-register` |

## 阶段 1：蓝图（Blueprint, N1）

**进入 check 清单**：
- BP 蓝图已 publish 且版本/hash 绑定（或已批准 delta + acceptance receipt）
- 业务语义、能力范围、模块边界已明确
- Product Gate：价值/优先级/目标指标/里程碑/发布假设已过审

**通过语义**：`bp-blueprint.yaml` 有效 → BP publish gate passed。
**阻断语义**：仅有原始 research/chat/repo inference/bare delta → 拒绝进入 UIUX 设计。
**如何满足**：走 `what-bp-should-do` 的 blueprint feedback loop；规划员在此阶段不重做 BP，只核验 BP 产物存在且有效。

## 阶段 2：UIUX 设计（UIUX, N2/N3）

**进入 check 清单**：
- `08_uiux-functional-spec.yaml` 存在且关键功能字段非 gap/空值（provider-neutral 功能基线，always required）
- `07_readiness.yaml` 的 uiux 维度 ready
- 视觉验收 gate：tokens / 设计规范 / 原型已就绪（与 functional spec 是两个独立 gate）

**通过语义**：P1 readiness 中 uiux 维度 passed。
**阻断语义**：`08` 缺失或关键功能字段仍为 gap → UIUX gate `not-ready/blocked`，不能仅因已生成 page candidate 就宣称 Ready。
**如何满足**：走 `what-frontend-coding-should-do` prepare 的 P0–P1 流程；视觉差异由 design provider（可选）补充，但不移除 functional 基线。

## 阶段 3：前端开发（Development, N3->N4）

**进入 check 清单**（这是规划员 hook 强制阻断的核心阶段）：
- P2 authorization：`outputs/frontend/10_planned/00_lifecycle.yaml` 的 `gates.P2.state=="passed"` 或 `implementation_authorization.state=="authorized"`
- `task.json.frontend_planner.gate_status == "passed"`（由 `task.py planner-gate --status passed` 录入）
- **组件选型/POC gate**：`outputs/frontend/10_planned/component-selection-register.yaml` 存在（fail-closed），且所有高风险组件（Data Grid / 图表 / 富文本 / 代码编辑器 / 文件上传 / PDF / 日期 / 树）状态为 `APPROVED`
- **架构约束**：`outputs/frontend/10_planned/architecture-constraints.yaml` 存在（fail-closed），声明唯一目录架构名 + 每层职责；任一层缺 `responsibility`/`public_api` -> block（目录漂移，log-2 §2）
- **状态归属**：`outputs/frontend/10_planned/state-ownership-matrix.yaml` 存在（fail-closed），每类状态有唯一 `owner`；任一状态缺 owner 或 owner 非唯一 -> block（状态归属漂移，log-2 §4 + 协议 18）
- **第三方适配**：`outputs/frontend/10_planned/vendor-adapter-registry.yaml` 存在（fail-closed），每个第三方库 `direct_usage_in_business_pages==forbidden` 且有 `adapter_dir`；违者 -> block（第三方直用，log-1 Q1 + log-2 §10）
- **迁移台账**（非 fail-closed）：`outputs/frontend/10_planned/migration-ledger.yaml` 仅迁移任务需要；台账存在且任一项 `legacy_remaining>0` 且 `zero_reference_verified!=true` -> block（旧实现未删除，log-2 §24 + §6）
- backend 相关 scope 至少有 current proposal（contract-first-parallel 允许 P3/P7 过而 P6 阻塞）
- `11_predevelopment-confirmation.yaml` + `10_action-responsibility-matrix.yaml` 已生成且 P2 绑定其字节
- **页面级 spec（opt-in）**：若 `outputs/frontend/10_planned/page-readiness-registry.yaml` 存在，则每个 Screen Blueprint 页面须有 `READY`/`CONDITIONAL` 条目（`PAGE_SPEC_READY`）；未启用时不拦。启用：`compile_frontend_page_spec.py --scaffold --confirm`

**通过语义**：以上全部 passed → `task.py start` 放行（planning -> in_progress），`trellis-implement` 派发 allow。
**阻断语义**：任一未过 → `task.py start` return 1（status 留 planning）；试图派 `trellis-implement` → PreToolUse deny + bilingual reason。
**如何满足**：
- P2：运行 `manage_frontend_lifecycle.py authorize`
- gate_status：运行 `task.py planner-gate <task> --status passed --stage <stage>`
- **五个事实源由 prepare lane 自动生成（derive + scaffold）**：运行 `python scripts/pomaster.py --project-root . --task-id <task> --review-range <range> --confirm prepare`（或独立运行 `compile_frontend_governance_factsources.py --project-root . --confirm`）。编译器从蓝图 baseline + 上游 `10_planned` 事实派生能派生的部分（状态归属行从 `02_process-task-interface` 的 states[] 派生、架构层从 `src/` 扫描、第三方适配从 `package.json` 派生），并脚手架其余部分。产出 schema-valid 且 gate 可解析，故"事实源缺失"的 fail-closed 不再命中；但下列决策字段留给你填（填完重跑 `pomaster prepare --confirm`，幂等不覆盖未变字段）：
- 组件选型：在 `component-selection-register.yaml` 中为每个高风险组件完成 `UNASSESSED -> REQUIREMENTS_DEFINED -> CANDIDATE -> POC_REQUIRED -> POC_PASSED -> APPROVED` 状态机；POC 必须验证项目最困难场景（不能只验证"能显示一个表格"）；非高风险组件不拦
- COMPONENT-GAP：注册表无合适组件时，创建 gap 记录，不得自行创造组件；阻断性 gap 必须先解决
- 架构约束：在 `architecture-constraints.yaml` 声明唯一目录架构名 + 每层 `{layer, responsibility, public_api, forbidden_imports}` + 禁止深层导入规则 + 新文件创建规则
- 状态归属：在 `state-ownership-matrix.yaml` 为每类状态（server/editing/ui/form/permission/workflow/async）声明唯一 `owner` + `storage`/`lifecycle`/`cleanup`
- 第三方适配：在 `vendor-adapter-registry.yaml` 为每个第三方库声明 `{library, version, purpose, adapter_dir, direct_usage_in_business_pages: forbidden, token_mapping}`；业务页面只 import 适配组件（如 `MasterEditableGrid`），不 import 第三方库
- 迁移台账：迁移任务在 `migration-ledger.yaml` 为每个迁移项声明 `{item, planned, actual, legacy_remaining, zero_reference_verified, deprecation_date, removal_date, affected_consumers[]}`；`legacy_remaining>0` 必须提供零引用证明

## 阶段 4：前端治理（Governance, N5–N8）

**进入 check 清单**：
- P3：授权范围前端代码 complete + 绑定 review range + 显式测试证据
- P4/P5：backend handoff receipt 与实际调用同步；`20_verified` sidecars + Anatomy 对应当前 review range
- closeout 前 MUST 运行 `audit-spec-intrusion` checkpoint
- 定期熵增审计 scan：同语义组件数 / 页面局部 CSS 覆盖数 / `!important` 数 / 未登记组件数 / 废弃引用数 等指标趋势

**通过语义**：P4+P5+维护 receipt 在一个非自引用 closeout basis digest 下完成 → P7。
**阻断语义**：open drift 阻塞 P5/P7；anatomy 缺失阻塞 closeout。
**如何满足**：走 `what-frontend-coding-should-do` maintain 流程 + `audit-spec-intrusion`；熵增扫描由 `foundation-governance` 建立的事实源与指标基线驱动。

## 与 hook 的关系（hook 读什么、何时阻断）

规划员 hook 由 `install_spec_enforcement.py` 注入，采用**双层阻断 (c)+(a-prime)**：

- **(c) cmd_start gate**：在 `task.py start` 翻转 planning->in_progress **前**调用 `_pomaster_eval_frontend_planner_gate`。未过则 return 1，status 留 planning。
- **(a-prime) subagent deny**：PreToolUse on `Task`，当 `subagent_type=="trellis-implement"` 且前端任务门禁未过时返回 `permissionDecision:"deny"`。

**hook 读取的事实源**（两道门共用同一 eval 逻辑）：
1. `task.json.spec_binding.protocols` —— 含 `master:` 前缀 = 前端任务（否则两道门 no-op）
2. `outputs/frontend/10_planned/00_lifecycle.yaml` —— P2 state（缺失/不可解析 fail-closed）
3. `task.json.frontend_planner.gate_status` —— 须为 `passed`
4. `outputs/frontend/10_planned/component-selection-register.yaml` —— 高风险组件须 APPROVED（缺失/不可解析 fail-closed）
5. `outputs/frontend/10_planned/architecture-constraints.yaml` —— 每层须有 responsibility/public_api（缺失/不可解析 fail-closed）
6. `outputs/frontend/10_planned/state-ownership-matrix.yaml` —— 每状态须有唯一 owner（缺失/不可解析 fail-closed）
7. `outputs/frontend/10_planned/vendor-adapter-registry.yaml` —— 每库须禁直用且有 adapter_dir（缺失/不可解析 fail-closed）
8. `outputs/frontend/10_planned/migration-ledger.yaml` —— 迁移项 `legacy_remaining>0` 须 `zero_reference_verified==true`（**非 fail-closed**：缺失=放行，仅迁移任务需要）

**hook 何时阻断**：
- 非前端任务 / 无 active task → 两道门 no-op（allow）
- 前端任务 + 任一 check 未过 → (c) return 1 + (a-prime) deny，bilingual reason 命名失败的 check 与满足方式
- 全部 check 过 → (c) return 0 + (a-prime) 落回 allow+rewrite

**hook 不做什么**：不重写 managed `.trellis/spec/frontend/*.md` baseline；不阻断 main session 直接改代码（已由 workflow.md 的 inline override 约束）；不做 protocol MUST/MUST NOT 解析（留给后续事实源 check）。

## 执行流程

1. 识别当前任务处于 4 阶段中的哪一段（读 `task.json` + `outputs/frontend/10_planned/00_lifecycle.yaml` 的四轨状态）
2. 对照该阶段的进入 check 清单逐项核验（pass/block）
3. block 项给出"如何满足"指引（指向对应事实源/命令/协议）
4. 全过后提示用户运行 `task.py planner-gate <task> --status passed --stage <stage>` 录入门禁，再 `task.py start`
5. 若 hook 已阻断，解释阻断的 check 与满足方式（reason 已含 bilingual 指引）

## 输出契约（pomaster 集成）

本 skill 每次调用产出至：

`outputs/skill-invocations/<YYYYMMDD-HHMMSS>-frontend-planner/`

包含：

- `report.md` - 主报告（Markdown），承载四阶段门禁核验结果、每阶段每条 check 的 ✅/❌ 状态、block 项的"如何满足"指引、当前 hook 读取的事实源快照
- `summary.html` - 面向人类的最终汇报（HTML），把四阶段门禁状态渲染为可视化流程图或评分表
- `artifacts/`（可选）- 若生成了阶段状态快照、check 清单导出等辅助资料，放此目录

**说明**：
- 本 skill 是**纯 prompt**，不带脚本；主 agent 在生成完中文 Markdown 报告后，自行渲染一份 HTML 汇总
- 门禁核验的**完整正文**归入 `report.md`；`summary.html` 只做摘要（每阶段状态 + 阻断项 + 满足指引链接回 `report.md`）
- 本 skill 只读事实源并给出 pass/block 判定与指引；门禁状态的写入由 `task.py planner-gate` 与 `manage_frontend_lifecycle.py authorize` 完成，五个事实源 artifact 由 `pomaster prepare`（`compile_frontend_governance_factsources.py`）自动生成，本 skill 不直接写 `task.json`、lifecycle 或事实源文件

---

> 作者：Paco | 版本：1.0.0 | 创建于 2026-07-30 | 依据：doc/log-20260730.md + log-20260730-2.md + 父任务 ADR-lite（双层阻断 (c)+(a-prime)）
