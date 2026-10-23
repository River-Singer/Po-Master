# SOP 节点图（v5）

PoMaster v5 引入的 **9 个纵向 SOP 节点**与 **4 个横向切面**是"用户需求 → skill 推荐"的意图分类骨架。它**不改**四条状态轨道（Planning / Implementation / Backend Contract / Anatomy）与 P0–P7 门禁定义，只在意图路由层增加节点 → skill 的推荐挂钩。

## 纵向节点

| ID | 节点 | 何时进入 | 归属 Owner | 关联 P-gate |
|---|---|---|---|---|
| N0 | 仓库审计 / 需求审查 | 项目冷启动、接手陌生仓库、需求初步梳理 | 无（只挂 skill） | P0 前置 |
| N1 | BP 蓝图 | 有异构业务材料需转结构化蓝图 | `what-bp-should-do` | P0/P1 |
| N2 | 视觉设计与 Handoff | 原型完成、需要 tokens / 设计规范传递前端 | 无 | P1/P2（与 N3 并行） |
| N3 | 前端准备（含架构选型） | BP 蓝图已就绪，正式开发前的前端评估 | `what-frontend-coding-should-do` (prepare) + `frontend-hard-spec` | P2 |
| N4 | Trellis 实施 | 用户授权后写代码 | Trellis native（`trellis-implement` / `trellis-check`） | P3.x |
| N5 | 质量与测试 | 提测、联调、发布前门禁 | `what-tester-should-do` | P4 |
| N6 | 前端维护 | 首次开发完成 & 每次前端变更后 | `what-frontend-coding-should-do` (maintain) + `what-backend-coding-should-do` (receiver) | P5/P7 |
| N7 | 文档与交付物 | 产出 docx/pdf/pptx/xlsx、内部沟通稿、artifact | 无 | P6/P7（与 N6 并行） |
| N8 | 收尾 | 所有 gates 通过，进入 native closeout | `trellis-finish-work` / `trellis-update-spec` | P7 |

**节点顺序不是流水线**：N2/N3 可并行，N6/N7 可并行；N5 是 P4 硬闸；N4/N6 分属"写代码"和"维护交付"，跨节点。

N5 的默认验证闭环由 `what-tester-should-do` 显式承载：编译验证计划 → 执行真实工具（非绿时进入失败诊断）→ 对 `CONTROL_DATA_FLOW` 的静态结论与运行时确认候选分层处理 → `replay-against-spec` → 交给 N8 closeout。若 POMaster vNext CLI 在座，对应命令是 `pomaster plan compile`、`pomaster plan run --diagnose-on-failure` 与 `pomaster control-data-flow analyze`；命令缺席时按 tester SOP 手工执行并诚实记录 `NOT_RUN`，不得把候选或缺席工具冒充绿灯。

## Backend 执行模式

Backend 使用现有节点，不新增结构节点；router 必须显式输出 `mode`，避免把普通开发与
Frontend proposal 审查混为一条路径。

| mode | 进入节点 | 适用意图 | 加载组件 | 允许动作 |
|---|---|---|---|---|
| `backend-lifecycle` | N4 prepare/实施、N6 maintain、N8 closeout | 普通后端开发、实现、维护、收口 | `what-backend-coding-should-do` + 必需依赖 `backend-hard-spec` | `scripts/pomaster.py --lane backend prepare\|maintain\|closeout\|status\|recover` |
| `receiver-only` | N6 contract review | Frontend proposal 的 Backend intake/review | `what-backend-coding-should-do` receiver；不要求 lifecycle 初始化 | `manage_backend_contract_response.py prepare\|compile` |

`receiver-only` 不运行 governance sync，不创建 `outputs/backend/**`，也不编译 Backend
Brief/Anatomy。`backend-lifecycle` 可读取同 task/review 的 receiver receipt，但不得改写
receiver 来源、response、Markdown 或 sync receipt。

## 横向切面

横向切面**跨越任意节点**触发，不占单独 P-gate。

| ID | 切面 | 触发条件 |
|---|---|---|
| X-DBG | 调试诊断 | 任何阶段异常、bug 反复复现、回归 |
| X-EXT | 外部工具 / 沙箱 | 需 agent-browser、Slack、Vercel Sandbox、Electron |
| X-META | 元层工具 | 造 skill、造 MCP server（极少触发） |
| X-REF | API 参考 | 需要调用 Claude / Anthropic API 时 |

## P0–P7 gate 关联

**P-gate 定义不改**。以下是"节点 → gate"的挂钩视图（仅用于路由推荐，不作为 gate 通过条件）：

- **P0（BP baseline/delta 有效）**：N1 主责；N0 可作为可选前置
- **P1（技术评估、UI/UX、实施计划就绪）**：N2、N3 主责
- **P2（用户授权 + hard-spec 现场核验 + backend proposal）**：N3 收尾
- **P3（授权范围前端代码 + 适用测试完成）**：N4 主责；N5 提供辅助
- **P4（backend handoff 与实际调用同步）**：N5 主责（质量门禁）；N6 触发
- **P5（20_verified sidecars + Anatomy 对应当前 review range）**：N6 主责
- **P6（Backend baseline + 联调/发布证据）**：N7 辅助（发布稿、release note）
- **P7（P4 & P5 + 维护 receipt 完成）**：N8 主责

## 术语表（供 `.zh.md` 翻译对齐）

统一翻译，避免路由关键字命中率下降：

| 英文 | 中文（首选） | 备用 |
|---|---|---|
| BP blueprint | BP 蓝图 | 业务蓝图 |
| handoff | 交接 / handoff | 移交 |
| baseline | 基线 | — |
| delta | 差量 / delta | 增量 |
| tokens | tokens / 设计变量 | 设计令牌 |
| anatomy | 解剖手册 / Anatomy | 代码解剖 |
| proposal | 契约提议 / proposal | 契约草案 |
| P-gate | P 门禁 | — |
| receipt | 回执 / receipt | — |
| skill catalog | skill 目录 | skill 清单 |
| intent | 意图 | — |
| SOP node | SOP 节点 | 工作阶段 |
| cross-cutting stream | 横向切面 | 横切能力 |

## 挂钩规范

- `pomaster/references/skill-index.md` 中每个 skill 条目必须写 `sop_node`（本文件定义的 ID 之一）与 `triggers` 关键字数组。
- `pomaster/scripts/router.py` 只读 `skill-index.md`，做关键字命中打分；不写盘、不调用 skill；输出附 `execution_hint: manual_invoke_only`。
- 节点新增或删除属于**结构迁移**，走 `.trellis/spec/pomaster/structure-migration-policy.md` 流程；PR-1 之后不允许在此文件外私自扩节点表。
