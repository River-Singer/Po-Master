# Approval Gate（审批与生效门禁）

> 解决"本来没通过，AI 自动标通过"。**"内容存在" ≠ "内容正确" ≠ "经过确认" ≠ "批准生效"。** AI 只能识别审批记录，**无权完成业务确认或审批**。

> 规范字段名全 skill 唯一：`approval_state` / `effective_state`（与 status-model.md、atomic-claims.md 一致）。

> **v0.10 业务确认记录完整字段**（确认机制基线管理）：附录业务确认表每行须含——`对象ID`（确认的是哪条规则/流程/字段）/ `对象版本`（防确认旧版本）/ `原结论`（确认前内容）/ `确认结果`（接受/修改/否决/延期）/ `生效范围`（适用模块·组织·版本）/ `附加条件`（是否有条件通过）/ `影响对象`（流程/页面/字段/接口/验收/迁移）/ `状态`（待确认/已确认/已批准/已生效）。确认关闭后须触发变更影响分析（见 `iteration-loop.md`）。

## 一、四组状态彻底分开

```
内容完整度 coverage_status : missing | partial | complete
证据状态   evidence_status : unsupported | reported | documented | corroborated | confirmed | inferred | conflicting
审批状态   approval_state  : draft | pending_review | reviewed | approved | rejected | superseded
生效状态   effective_state : not_effective | effective | expired | withdrawn
```

> 即使 coverage=complete、evidence=confirmed，若 `approval_state≠approved` 或 `effective_state≠effective`，也**不得**标"已确认/已通过/已生效"（高风险对象尤其严格，见 §6）。

示例：
```yaml
formula_id: FORMULA-001
coverage_status: complete
evidence_status: documented
approval_state: pending_review       # 仅文档记录，未审批
effective_state: not_effective        # 未生效
# → 高风险对象：正文标【待审核】，不得标"已确认/已生效"
```

## 二、最高规则：AI 不能完成状态跃迁

**AI 可判断材料中是否存在确认/审批记录，但 AI 本身无权把：**
- 待确认 → 已确认（evidence 维度，须业务负责人确认/签字）
- 待审核 → 已批准（`approval_state` 维度，须 APR-xxx 记录）
- 待验收 → 已通过（**maturity/readiness 维度**：`maturity: dev_ready→accepted` / `readiness: Dev Ready→Accepted`，须验收记录或 Golden Sample 业务确认）

**跃迁必须绑定可追溯的人工记录（确认记录 / APR / 验收签字）。**

## 三、AI 仅在以下条件全部满足时才能标 `approval_state=approved`

- 输入中存在明确审批记录（APR-xxx）；
- 能识别审批人 **及其角色/权限**（见 §5 `approver_role`/`approver_authority_level`，须与 background-discovery 裁决人画像一致）；
- 审批人**具备该对象的审批权限**；
- 审批对象与版本明确；
- 审批结论明确是"通过"（不是"已看/原则同意/待修改后通过"）；
- 审批时间明确；
- 无后续材料将其推翻。

否则只能标：`【已陈述·待确认】` / `【待审核】` / `【有条件通过】`。（不再使用规范 12 标签集外的【已审阅】——reviewed 一律用【待审核】。）

## 四、审批推断陷阱（这些话 ≠ 已批准）

| 原话 | 不能自动解释为 |
| --- | --- |
| "大致没问题" | 已批准 |
| "先这么做" | 正式规则已生效 |
| "原则上可以" | 无条件通过 |
| "你们整理一下" | 内容已确认 |
| "后面再细化" | 当前版本完整 |
| "以前就是这么算的" | 当前公式有效 |
| "系统应该支持" | 已进入本期范围 |
| "领导看过了" | 已正式签署 |

## 五、审批记录 APR-xxx（像参考文献一样引用）

不写"该规则已通过"，应写：`该规则已由业务负责人批准并自指定日期起生效。[APR-003]`

| 审批编号 | 审批对象 | 版本 | 审批人 | 审批人角色 | 权限等级 | 结论 | 条件 | 日期 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| APR-003 | 成本计算规则 | V1.2 | 张三 | 业务负责人 | A | 通过 | 无 | 2026-07-05 |
| APR-004 | 移动端范围 | V0.8 | 产品委员会 | A | 有条件通过 | 仅支持查询 | 2026-07-06 |

> `审批人角色`/`权限等级` 用于校验"审批人具备权限"门禁；权限来源对齐 background-discovery 的裁决人画像。

## 六、与 status-model / evidence-gate / labels 联动

- **高风险对象**（公式/口径/税务/价格/权限/审批/合规/数据删除/接口契约/迁移映射/验收——以 `evidence-gate.md` §2 为 SSOT）：须 evidence=confirmed **且** `approval_state=approved` **且** `effective_state=effective` 才进正式正文标【已确认】。
- **高风险对象** evidence=confirmed 但 `approval_state=pending_review` → 正文【待审核】（**不**标【已确认】）。
- **非高风险**内容：evidence=confirmed 且 `effective_state=effective`（未被推翻）即可【已确认】，无需走审批。
- `approval_state=approved` 但 `effective_state=not_effective` → 【有条件通过】（条件=未生效），进附录 A。
- `approval_state=rejected/superseded` → 不得作为当前依据；正文标注"已否决/已替代（不采用）"，**非**正面标签、不进 12 标签集，仅作废弃说明。

## 七、合法跃迁（状态机）

```
approval_state : draft → pending_review → reviewed → approved | rejected
                                                 └→ (新版本出现) → superseded
effective_state: not_effective →(approved 且生效条件满足)→ effective → expired | withdrawn
```
> `rejected→pending_review`（改后重审）、`effective→not_effective`（撤回重审）等回退**必须由新 APR 驱动**，AI 不得自行回退。

## 八、状态链（与 labels-and-marking 同步）

```
信息缺失 → 来源陈述 → 待确认 → 证据已确认 → [高风险:待审核 → 有条件通过/已批准] → 已生效
(coverage)  (evidence)            (evidence=confirmed)   (approval_state)         (effective_state)
```
- 链中"证据已确认"= evidence=confirmed，**不等于**正文标签【已确认】。
- **非高风险**：证据已确认 + effective=effective → 正文【已确认】。
- **高风险**：证据已确认 → 正文【待审核】；须 approval=approved + effective=effective 才升【已确认】。
> 跃迁只能由人工记录驱动；AI 只标注当前所处状态。
