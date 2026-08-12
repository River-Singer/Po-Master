# Frontend artifact pipeline v3

## Delivery truth extensions

- `10_planned/10_action-responsibility-matrix.yaml` is the typed page/scene/action/acceptance denominator. Every current action has exactly one explicit responsibility disposition; modules are grouping only.
- `10_planned/11_predevelopment-confirmation.yaml` and `30_generated/FRONTEND-PREDEVELOPMENT-CONFIRMATION.md` are deterministic decision views. They exclude lifecycle, themselves, P2 receipts, and generated Markdown from their source generation.
- `10_planned/authorizations/<task-id>.p2.yaml` binds the exact confirmation/matrix bytes and fine-grained stable-ID scope. Any source-generation change invalidates it.
- `20_verified/07_ui-content-truth-map.yaml` is the production-route AST content inventory required by Anatomy P5/P7. Its single `extractor_profile` is selected deterministically from the completed closure: React JSX/TSX uses `CONTENT-EXTRACTOR-REACT-TREE-SITTER`, Vue 3 SFC uses `CONTENT-EXTRACTOR-VUE3-TREE-SITTER`, and a mixed render closure fails closed instead of silently under-counting either framework.
- The `frontend-content-truth-evidence` overlay (`--evidence`, or `--frontend-content-evidence` at root) is `schema_version: 4`, and every entry records the `wording_digest` of the item it adjudicated. A content item's stable ID answers only "which position": script slots are keyed on a sibling field so they survive array reordering, which makes the ID copy-insensitive by design. An entry with no recorded wording, or one recorded against wording that has since been rewritten, therefore blocks that one item (`CONTENT-EVIDENCE-WORDING-UNRECORDED` / `CONTENT-EVIDENCE-WORDING-STALE`) and leaves it `discovered`. A file still at `schema_version: 3` is read, not rejected, so it degrades item by item instead of aborting the scan.
- `20_verified/08_current-state.yaml` projects seven orthogonal conditions by source generation and is the last commit marker of the root PoMaster transaction.

Use `pomaster/scripts/pomaster.py` for the unified dry-run/confirm transaction. Its journal lives in orchestrator-owned `outputs/.pomaster/**`; this does not change Frontend, BP, Backend receiver, or Trellis ownership.

## 1. 权威与运行模式

Frontend 只把已批准、已生效且带版本/hash 的 BP 蓝图或正式决定增量当作产品事实。技术评估、UI/UX 功能规格、实现计划、仓库扫描和运行结果都是派生证据，不得反向修改 BP 语义。

v3 提供两个可独立恢复的入口：

- `prepare`：开发前编译 `10_planned/**`、`FRONTEND-IMPLEMENTATION-BRIEF.md` 和并行后端 proposal；不得生成 Anatomy。
- `maintain`：开发后读取 task、review range、代码、API、测试和 runtime 证据，维护 `20_verified/**`、backend handoff、Anatomy 和 receipt；不得强迫重跑完整 prepare。

`ui-ux-pro-max` 等外部 provider 只是可选增强输入。无 provider 时仍必须生成 provider-neutral `08_uiux-functional-spec.yaml`。

## 2. 四轨生命周期

`00_lifecycle.yaml` 必须分别保存四条轨道，禁止由一个 phase 推导全部状态：

```text
planning: intake | assessing | needs-bp | plan-ready | implementation-authorized
implementation: not-started | in-progress | frontend-code-complete | verified | failed
backend_contract: not-applicable | proposal-drafting | proposal-synced
                  | confirmed | baseline | integration-verified | drifted
anatomy: absent | current | stale | reconciling | blocked
```

`implementation_mode` 在授权前允许 `undecided`；授权时必须是 `integrated` 或 `contract-first-parallel`。每条 track 只强制 `state`，时间、证据和 blockers 在没有事实时应为空或缺席，不得生成伪时间。

P0–P7 gate 必须全部存在，状态为 `pending / passed / blocked / not-applicable`。初始化时只能根据正式 baseline 把 P0 置为 passed；不得提前通过其余门禁。

## 3. 锁定输出拓扑

物理路径由 `schemas/contract-index.json` 锁定：

- `00_input/**`：BP 权威输入。
- `10_planned/**`：开发前派生模型；只允许 planned 语义坐标。
- `20_verified/**`：开发后仓库/API/test/runtime 证据；Anatomy 单 lane 回执固定在 `lane-receipts/anatomy/**`，聚合 frontend maintenance receipt 固定在 `receipts/*.maintenance.yaml`，二者不能混用。
- `30_generated/**`：其它开发前生成的确定性视图（如 `FRONTEND-PREDEVELOPMENT-CONFIRMATION.md`）。
- `.trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md`：开发前单一人类视图（阶段 1 从旧 `outputs/frontend/30_generated/` 迁入 spec 树的活手册）。
- `handoffs/frontend-to-backend/**`：独立并行契约泳道。
- `.trellis/spec/guides/frontend/FRONTEND-ANATOMY.md`：开发后单一、自包含的人类操作与代码解剖手册（阶段 1 从旧 `outputs/FRONTEND-ANATOMY.md` 迁入 spec 树的活手册）。

路径属于版本化 API。修改文件名或根目录必须提供迁移，不得静默改名。

## 4. planned-only 约束

开发前文档可以包含业务、process、task、page、state、scene、slice、acceptance 和 frontend-hard-spec semantic ID，但不得包含或暗示真实仓库坐标：

```text
path / file_path / symbol / line / line_start / line_end
commit / blob_hash / file_sha256 / repository_revision
```

`06_traceability-plan.yaml` 的节点状态只能是 `planned / stale / missing`，边证据只能是 `transitive-candidate / unknown`。它与开发后的 `05_traceability-impact-graph.yaml` 是不同事实层，不能互相覆盖。

## 5. prepare 编译契约

准备编译按以下顺序执行：

1. 验证 BP baseline/delta authority 与 hash。
2. 完成九维技术审计；有 `bp-feedback` 项时，反馈 register 必须完整且阻断项已解决或明确阻断。
3. 编译 domain、process/task/page/state/scene 和 traceability plan。
4. 编译 provider-neutral UI/UX 功能规格。
5. 编译 `frontend-implementation-plan`，记录实施模式、切片、依赖、验收、blockers 和适用 hard-spec semantic ID。
6. 确定性渲染 `FRONTEND-IMPLEMENTATION-BRIEF.md`。
7. `prepare` 只能停在 P1/`plan-ready`，P2 保持 `pending`。只有独立的 lifecycle `authorize` 在绑定授权范围、期限、失效条件、当前 `task.json.id` 与 canonical frontend-hard-spec context 后，才能把 planning 提升为 `implementation-authorized` 并把 P2 置为 passed。

coverage receipt 必须绑定每条完整 technical assessment 的 canonical hash；修改 disposition、priority、冲突、选项或其他授权语义都会使 receipt 失效。外部 feedback register 必须绑定当前 assessment hash，并精确覆盖由正式 feedback manager 生成的问题 ID 与不可变字段。任何终态反馈必须同时提供真实 `blueprint-decision-delta` 与其 acceptance receipt；编译器重新验证 delta、重建 receipt 后逐字段比对，禁止只信任登记册或孤立 receipt。

`contract-first-parallel` 模式下，Backend/API owner 尚未确认 baseline 不阻止前端授权；相关范围必须至少有 current proposal，联调和发布继续由 P6 阻断。`integrated` 模式可以要求 confirmed/baseline 后再授权。

## 6. 单一 Implementation Brief

Brief 只从 `00_input/**` 与 `10_planned/**` 编译，至少包含：

- BP 版本/hash、业务目标与范围；
- process、task、候选页面、交互和状态；
- provider-neutral UI/UX 功能合同；
- 技术评估、BP 反馈状态和工程决策；
- 实施切片、依赖、验收计划和 blockers；
- frontend-hard-spec semantic ID 引用。

Brief 不复制 hard-spec 正文，不读取生成 Markdown，不包含虚构路径/symbol/hash，也不得创建、覆盖或引用 `FRONTEND-ANATOMY.md` 作为当前实现。

## 7. 开发后与后端泳道边界

后端 feature source 和 contract 使用两条正交状态：

```text
authority_state: proposal | confirmed | baseline | changed
implementation_state: planned | discovered | verified | stale | missing
```

Frontend 只能发布 proposal；Backend/API owner 的权威引用才能提升 confirmed/baseline。feature index 的 `source_digest` 是按 `feature_id` 排序后的 canonical feature 文档数组 SHA-256，不包含 index 自身。

Anatomy 只能从机器源编译。没有 verified implementation evidence 时，正式写入必须 fail closed 并保留上一版有效文件。

## 8. 写入与验证

- 所有 writer 默认 dry-run，只有显式 `--confirm` 写入。
- 先在同一文件系统 staging，全部校验通过后原子替换。
- 相同输入重跑必须 byte-identical；内容相同时不得改写 mtime。
- 失败不得损坏已有输出。
- v2 validator 和 CLI 保留迁移期兼容；v3 新项目必须显式使用 v3 validator/编译模式。
- 不修改 Trellis runtime、hook、workflow 或配置。hard-spec 注入使用 Trellis 原生 task context。
