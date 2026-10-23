---
name: what-tester-should-do
description: "Route quality-gate, testing, and debugging sub-skills for enterprise Web delivery. Use when the user requests pre-release quality gates, test planning, coverage checks, hypothesis-driven debugging, or bug-hunt SOPs. This role owns no `outputs/**` write authority; it exposes a curated sub-skill catalog for main-agent-mediated invocation."
---

# What Tester Should Do

测试与质量 role component。承接**质量门禁（N5）**与**跨阶段调试（X-DBG）**两类工作：提测前的测试计划与范围确认、验证计划真实执行与失败诊断、八类综合验收（CODE / ARCH / SMOKE / BUSINESS / PERFORMANCE / SECURITY / COMPATIBILITY / NF）、控件数据流的静态结构审计与运行时补证、发布前的最终质量报告、以及任何阶段出现 bug 反复复现时的假设驱动调试 SOP。

本 component **不持有 `outputs/**` 写权限**，也不改 `.trellis/spec/**`。sub-skill 内附的 scripts（例如 quality-gate 的 4 个 mjs）只在主 agent 与用户显式确认后执行，pomaster 自身不代跑。

## SOP 节点归属

- **主责节点**：N5（质量与测试）
- **关联横向切面**：X-DBG（调试诊断，跨节点触发）

## Sub-skill 索引

- **`quality-architecture-gate`** — 事前-事中-事后三阶段闭环的前端质量/架构综合验收；静态控件数据流归入 `ARCH / CONTROL_DATA_FLOW_STATIC`，运行时补证归入 `SMOKE`/`BUSINESS / CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION`。路径：[`skills/quality-architecture-gate/SKILL.md`](skills/quality-architecture-gate/SKILL.md)
- **`debug-mode`** — 假设驱动的调试 SOP：生成假设 → 埋点 `#region DEBUG` 日志 → 重现 → 归因 → 最小修复 → 清理埋点。路径：[`skills/debug-mode/SKILL.md`](skills/debug-mode/SKILL.md)
- **`replay-against-spec`** — 对照 `.trellis/spec/**` 复盘当前 task 的代码与证据，检出代码违反 spec `MUST NOT` / `MUST` 条款、action-responsibility matrix 不一致、字段名/口径漂移与无测试覆盖四类语义违规。与 `quality-architecture-gate` 的 ARCH 类别（目录/依赖/公开入口结构违规）互补。路径：[`skills/replay-against-spec/SKILL.md`](skills/replay-against-spec/SKILL.md)

（后续 PR 会挂入 `vue-testing`、`webapp-testing`、`vue-debug-guides`，届时基于真实使用日志拍板去重决策。）

## N5 开发 agent 显式执行链

当目标项目已安装 POMaster vNext CLI，开发 agent 必须把下列链路视为 N5 默认闭环，而不是等待用户逐条点名：

1. `pomaster plan compile --task <TASK.*>`：从任务 acceptance、影响闭包与 catalog 绑定编译本轮验证义务。
2. `pomaster plan run --task <TASK.*> --execution-id <AGX-n> --diagnose-on-failure`：调用真实 tool binding，写入 GRN；失败、阻塞或 NOT_RUN 保持非绿并进入诊断。
3. 对 `CONTROL_DATA_FLOW` 结果分层处理：`pomaster control-data-flow analyze [--report-only]` 是受信静态生产者；静态 `unknown` 与 `runtime_confirmation_required` 只生成运行时确认候选，不能冒充已验证。
4. 在已确认测试范围内执行运行时确认候选，把证据与对应控件链绑定。
5. 调用 `replay-against-spec` 对照 `.trellis/spec/**` 复盘实现与证据。
6. 只有上述义务满足后，才把任务交给 N8 closeout。

如果命令、tool binding 或运行环境缺席，转入本 role 的手工 SOP，并将相应步骤记为 `NOT_RUN` 或 blocked；禁止把工具缺席、候选列表或人工目测写成绿灯。

## 使用协议

1. 用户描述需求 → 主 agent 跑 `python scripts/router.py --intent "<用户原话>"`
2. router 若返回 `owner_component: what-tester-should-do`，主 agent 读**本 SKILL.md** 获取 role 上下文
3. 定位到 `recommended_skills[]` 里的具体 sub-skill，打开该 sub-skill 的 `SKILL.md`（中文原生）
4. **sub-skill 内 scripts 的执行**：
   - `quality-architecture-gate/scripts/*.mjs`：由主 agent 与用户确认后 `node` 执行
   - `debug-mode`：会临时修改源码埋点并写 `{project_root}/.claude/debug.log`；结束时**必须清理埋点**（其 SKILL.md 内已规定）
5. **产出统一落到 `outputs/skill-invocations/<t>-<skill-id>/`**：至少含 `report.md`（主报告）与 `summary.html`（面向人类的最终汇报）。skill 内部脚本已按此路径产出（quality-gate 的 `create-report-output.mjs` 会自动建目录）。目录规范见 [`references/skill-catalog-contract.md`](../../references/skill-catalog-contract.md)。

## 边界

- 不占任何 `outputs/**` 写权限（`active_roots: []`）
- 不写 `.trellis/spec/**`
- 不生成 BP 蓝图 / 前端实施 brief / Anatomy
- 与 `what-frontend-coding-should-do` 的 `maintain` 模式的关系：tester 是"发布前门禁 + 现场调试"；maintain 是"发布后 Anatomy 维护"。二者互补，不重叠。
- 与 `frontend-hard-spec` 20-testing-protocol 的关系：hard-spec 规定"测试怎么写"；tester 规定"提测/发布/线上 bug 时按什么 SOP 走"

## 组件回执

按 pomaster 契约返回 `load_state: loaded` + `decision: no_relevant_impact | changed | already_current | blocked`。本 role 无实际写入 outputs 的行为。

## 参考

- [`../../references/sop-node-map.md`](../../references/sop-node-map.md)
- [`../../references/skill-catalog-contract.md`](../../references/skill-catalog-contract.md)
- [`../../references/skill-index.md`](../../references/skill-index.md)
