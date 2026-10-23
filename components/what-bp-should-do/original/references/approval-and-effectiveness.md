# Approval and Effectiveness Gate

“材料存在”“业务确认”“批准”“生效”是不同事件。AI 只识别记录，不代表任何业务角色批准。

## BP 批准收据 `bp-approval-receipt`

将 blueprint 从 `compiled` 提升为 `published` 不依靠 blueprint 自声明，而依靠一份独立的 `bp-approval-receipt` 文档记录批准与生效事件。该收据由业务审批人/权威机构签发，并绑定到精确的 blueprint bytes：

```yaml
schema_version: 1
document_type: bp-approval-receipt
authority: bp-owner
approval_id: APR-ORDER-1
blueprint_id: BP-ORDER
blueprint_version: 1.0.0
blueprint_sha256: 0000000000000000000000000000000000000000000000000000000000000000
blueprint_artifact_sha256: 0000000000000000000000000000000000000000000000000000000000000000
approver_authority: BP-OWNER-ORDER
approver_ref: APPROVAL-ORDER-1
scope_ids: [MODULE-ORDER]
decision: approved
approved_at: 2026-07-15T10:00:00+08:00
effective_from: 2026-07-16T00:00:00+08:00
supersedes: []
evidence_refs: [EVIDENCE-ORDER-1]
```

- `approval_id` 必须以 `APR-` 为前缀；
- `blueprint_sha256`/`blueprint_artifact_sha256` 必须是 64 位十六进制 sha256，分别绑定 blueprint 业务 payload 与完整制品 bytes；
- `decision` 当前仅允许 `approved`；
- `scope_ids` 与 `evidence_refs` 非空；
- 生效时间、批准人权限与替代链必须明确。

## 旧的逐对象 APR 记录

每次确认、批准、拒绝、撤回或替代至少记录：

```yaml
approval_id: APR-...
object_id: RULE-...
object_version: 1.2
original_conclusion: ...
decision: approved
scope_ids: []
conditions: []
affected_ids: []
approver: ...
approver_role: ...
authority_ref: ...
decided_at: ...
effective_from: ...
supersedes: []
evidence_refs: []
```

## 校验

仅在以下条件全部满足时写 `approval_state=approved`：

- 审批对象、版本和范围明确；
- 审批人身份、角色和业务权限可验证；
- 结论明确为批准，不是“已看”“原则同意”或“先这样”；
- 条件、时间和替代关系完整；
- 无更新的有效来源推翻该结论。

`effective_state=effective` 还要求批准已到生效时间且生效条件满足。

`artifact_state=published` 要求存在对应的 `bp-approval-receipt`，将 `compiled` 候选制品正式提升为当前 baseline。候选阶段允许保持 `artifact_state=compiled` 而不伪造批准/生效状态。

收据（`outputs/bp/30_publish/bp-approval-receipt.yaml`，`schema_version: 2`）绑定的是蓝图的**语义指纹** `blueprint_semantic_sha256`（profile `bp-blueprint/2`：剥离 `blueprint.{sha256,artifact_state,approval_state,effective_state,issued_at}` 与 `provenance.working_sources`），不是原始字节哈希。因此对 `compiled` 候选签发的收据，在业务内容不变地提升为 `published` 后仍然有效；业务内容任何改动都会使收据失效，必须重新签发。

- 下游（前端 intake）与 BP 发布链 maintain 都要求当前收据（`draft`/`compiled` 候选只在 `bp-blueprint-candidate` 候选链维护，不需要收据）：语义指纹一致、范围覆盖蓝图 `scope_ids`、批准与生效时间已到；否则 fail closed，错误码 `MAINTAIN_EVIDENCE_DRIFT` / `reason_code: BP_APPROVAL_RECEIPT_REQUIRED`，并给出可直接执行的 `emit_bp_approval_receipt.py` 恢复命令。
- `schema_version: 1` 的旧收据没有语义绑定，按 UNDECIDABLE 处理：用 schema 2 重新签发，不做隐式升级。
- 已经 `published` 但从未签发收据的历史蓝图，只能用 `--retroactive --reason <原因>` 补签；补签必须写明原因，且只适用于已发布蓝图。
- `--from-working-sources` 在内存中按当前工作源编译后签发，用于工作源已更新、尚未重新编译的场景；默认 dry-run，`--confirm` 才写盘。
- 提升只走 `compile_bp_blueprint.py --promote --approval-receipt <收据> --confirm`：先验证收据对当前工作源编译出的 `compiled` 候选仍然有效（语义指纹、id/version、范围、生效时间），再把 Background Card 的三个状态字段改为 `published/approved/effective`、重编译，并原子写出 Background Card、`bp-blueprint.yaml` 与 canonical guide。收据不匹配时不写任何文件，并给出重新签发命令。禁止手改三个状态字段来"发布"。
- BP 维护事件的 facts 层同样使用该语义指纹（`fingerprint_versions.facts: 2`），因此业务内容不变的提升、重新签发日期只算 provenance 推进，不算事实变化。

## 高风险业务对象

公式、财务/税务/价格口径、权限语义、审批规则、合规、数据删除、风险接受和业务验收必须有明确批准与生效证据。缺证据时保留候选或 blocker，不生成正式结论。

## 变更传播

决定关闭后必须：

1. 更新关联 claim 与业务对象状态；
2. 计算受影响的流程、规则、状态、权责、业务验收和范围 ID；
3. 使旧结论失效或归档；
4. 重新计算业务完整性；
5. 发布新蓝图版本或正式 decision delta；
6. 生成 BP maintenance receipt；由下游消费者在接入 delta 时生成自己的 acceptance receipt。

不得把技术实现对象列为 BP 决定的权威对象；BP 只说明必须保持的业务语义和业务后果。
