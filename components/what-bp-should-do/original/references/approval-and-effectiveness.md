# Approval and Effectiveness Gate

“材料存在”“业务确认”“批准”“生效”是不同事件。AI 只识别记录，不代表任何业务角色批准。

## APR 记录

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
