# 前端到后端并行交接契约 v3

## 目标与权属

前端在开发前即可基于正式 BP 蓝图提出后端 capability 与 transport proposal；`FRONTEND-ANATOMY.md` 不存在不影响 proposal 编译。Frontend 负责让 proposal 与实际前端调用持续一致，但不能把 `proposal` 自行提升为 `confirmed`、`baseline` 或 `changed`。后三种状态必须引用 accountable Backend/API owner 的批准记录。

后端交接与前端实现、Anatomy 是正交泳道。未取得 Backend baseline 不否定前端代码完成；它只保持相应联调或发布门禁。前端完成或维护任务关闭前，交接必须与当前 API client、schema、mock、错误与权限处理同步，或者产生 `no_relevant_impact` 回执。

## 锁定目录

```text
outputs/handoffs/frontend-to-backend/
├─ source/
│  ├─ index.yaml
│  └─ <feature-id>.yaml
├─ contract.yaml
├─ FRONTEND-TO-BACKEND.md
└─ sync-receipts/<task-id>.yaml
```

`source/**` 是模块化机器维护源。`contract.yaml` 与 `FRONTEND-TO-BACKEND.md` 是同一 source digest 的确定性编译结果，不得直接维护。每个 task 的 sync receipt 记录本次审查是否改变了交接；它不是 Backend 的批准凭证。

## Source index

`source/index.yaml` 使用 `schema_version: 3`、`document_type: frontend-backend-handoff-index`，至少包含：

- `blueprint_sha256`：正式 BP baseline/delta 的 SHA-256；
- `feature_ids`：按稳定 ID 排序的完整 feature 清单；
- `source_digest`：按 `feature_id` 排序，把每份 feature source 规范化为 canonical JSON 后组成数组并计算 SHA-256。index 本身不进入该 digest，避免自引用。

index 中的 ID 必须与 `source/<feature-id>.yaml` 一一对应；未登记文件、缺失文件、重复 ID、BP hash 不一致均 fail closed。

## Feature source

每份 `frontend-backend-feature-source` 至少包含：

- `blueprint_sha256` 与 `feature_id`；
- `capability`：业务能力、业务 task/page/scene/acceptance 关联和 requested owner；
- `authority_state`：`proposal | confirmed | baseline | changed`；
- `implementation_state`：`planned | discovered | verified | stale | missing`；
- `transport`：operation、method/path、request/response fields、enum、error、auth、permission、idempotency 与 concurrency；
- `frontend_usage`：计划引用或真实 repository-relative file + stable symbol 坐标；
- `backend_authority_ref`：Backend/API owner 批准引用；
- `integration_evidence`：测试、运行时、契约或受控 API capture 证据；
- `drift`：期望、实际、影响、责任人与解决状态。

`proposal` 禁止携带伪批准。`confirmed`、`baseline`、`changed` 必须携带非 Frontend 的 Backend/API owner 记录；`baseline` 还必须绑定 contract version、权威来源与来源 SHA-256；`changed` 还必须说明 previous version、影响、兼容/迁移与回滚。

## 双状态与实际调用绑定

Authority 和 implementation 不合并：

```text
authority_state: proposal | confirmed | baseline | changed
implementation_state: planned | discovered | verified | stale | missing
```

编译器为每个 operation 计算 `operation_digest`。该 digest 覆盖字段、枚举、错误、权限、认证、幂等和并发等 transport 语义。`discovered`/`verified` 的真实 frontend usage 必须引用该 digest。任何 API、字段、枚举、错误、权限或协议语义变化都会让旧 usage digest 失配，并阻止交接被视为 current；Frontend 不能只更新文档状态来掩盖实现漂移。

`verified` 还必须有 repository-relative file、stable symbol、file SHA-256 和可追踪 integration evidence。静态发现只能进入 `discovered`。`stale`/`missing` 或未解决 drift 会产生 blocked receipt；proposal 未获批准只阻止相应 integration/release，不阻止 proposal 同步或 contract-first-parallel 前端开发。

## 编译与回执

使用：

```text
python scripts/compile_frontend_backend_handoff.py \
  --project-root <repo> \
  --task-id <task-id> \
  --review-range <review-range>
```

命令默认 dry-run；`--confirm` 才写入。`--no-relevant-impact` 只在 source 与已有 contract 一致或两者均无后端范围时成立；它不得掩盖未编译的 source 变化。

receipt 至少记录：`blueprint_sha256`、`task_id`、`review_range`、`lane=backend-handoff`、可供生命周期消费的 `state`、`decision`、`source_digest`、`affected_stable_ids`、`changed_outputs`、`validations`、`evidence` 和 `blockers`。`changed_outputs` 必须包含本次实际创建的 sync receipt 自身；聚合维护结论时把这类元数据输出与 contract/Markdown 业务交付物分开计算。`state` 根据机器 contract 与精确绑定的 Backend response 推导为 `not-applicable / proposal-synced / confirmed / baseline / controlled-change / integration-verified / drifted`，不能由调用者自行声称。`decision` 只能是：

- `changed`：source 编译导致真实输出变化；
- `already_current`：同一 source 已是 current；
- `no_relevant_impact`：本 task 的 review range 没有后端契约影响；
- `blocked`：source、真实 usage、drift 或写入前完整性不满足。

同一 task/review/source 重跑复用已落盘回执，不改变任何输出 bytes/mtime；CLI 可报告本次运行已 current。contract、Markdown 与 receipt 先完整 staging，再在一个回滚边界内替换。已有生成物若不匹配受信 receipt 的 hash，视为人工冲突并停止，禁止静默覆盖。

## Markdown 内容

`FRONTEND-TO-BACKEND.md` 是给 Backend/API owner 的单一自包含视图，按 feature 说明：业务能力、双状态、候选 operation、字段/枚举/错误/权限、前端实际 usage、批准引用、集成证据、drift、联调与发布阻断。它不包含前端代码规范、目录规范或 frontend-hard-spec 正文。

## Authoring、候选标准与接收响应

`manage_frontend_backend_source.py` 是 v3 source 的唯一受支持 authoring
入口，提供 `init/audit/update/reconcile`，自动计算 index digest，并在迁移
诊断中保留 unknown/TODO，而不是编造 BP 或 Backend 答案。`.yaml` 输入可用
普通 safe YAML；禁止重复键、anchor/alias、显式 tag、多文档或非 JSON 值。
生成的机器文件使用 canonical JSON-compatible YAML。

compiler 从同一 normalized model 生成 `contract.yaml`、完整且明确标注为
proposal 的 OpenAPI 3.1.1 `candidate-openapi.yaml`、Markdown 与 receipt。
HTTP/OpenAPI 3.1 是首个 adapter；GraphQL、RPC 和 event source 必须返回
`UNSUPPORTED-PROTOCOL`，不得损失语义地伪装为 OpenAPI。

每份新 index 应携带稳定 `contract_id` 与 `proposal_version`。compiled contract
生成不可自引用的 `proposal_binding`，并绑定 candidate OpenAPI hash。P2 authorize
必须从 canonical persisted contract 重算 source、contract、candidate OpenAPI、
Markdown 与 same-task producer receipt，并把 byte hashes 写入 authorization
attestation；detached dictionary 或复制路径不能通过。Backend
receiver 另行绑定 exact persisted contract bytes，在
`outputs/handoffs/backend-to-frontend/**` 记录 intake/review、needs-change、
rejected、confirmed、baseline 或 changed。Frontend 不得修改、复制或在自己的
source 中伪造该响应；legacy `backend_authority_ref` 只为现有 v3 source 的一轮
兼容保留。

## 独立架构维度与多维就绪度

架构记录至少覆盖 code organization、rendering、state ownership、UI
composition、deployment topology、repository topology、client/backend
adaptation、transport protocol、realtime/async 与 domain-rule placement。
每条记录有稳定 ID、scope、applicability、当前观察、options、selected value、
decision state、rationale、evidence、accountable owner、ADR/approval ref 与
reassessment trigger。FSD 不推出 BFF，BFF 不推出 REST/GraphQL，GraphQL 也
不推出 BFF；任何维度都不得隐式选择另一个维度。

readiness 分开计算 proposal completeness、backend review、authority、frontend
implementation evidence、provider/integration verification 与 release readiness。
compatibility 字段 `handoff_status.integration_ready` 仍保留，但不再代表这些
维度已经合并。candidate resource 的 role 必须是 `candidate-api-resource`，
不得称为 database schema。
