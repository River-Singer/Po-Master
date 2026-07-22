# Business Gap Taxonomy

| Type | Meaning | Required handling |
| --- | --- | --- |
| missing | 完全没有必需业务语义 | 提问并记录业务后果 |
| partial | 对象存在但必填字段不足 | 列出缺字段 |
| ambiguous | 无法唯一解释 | 列候选解释并指定裁决人 |
| unsupported | 无可定位证据 | 补来源或不采用 |
| expired | 来源已过期 | 重新确认版本和生效 |
| conflicting | 来源结论冲突 | 保留双方并正式裁决 |
| duplicate | 语义重复 | 合并并保留 merged_into |
| orphan | claim 或对象无业务承接 | 补目标/流程/owner 或不采用 |
| unobservable | 业务结果不可观察 | 重写业务验收语义 |
| untraceable | 无法回到来源 | 阻断发布 |
| dependency_blocked | 依赖正式决定 | 记录 owner、期限和影响 |
| scope_unknown | 不确定是否本期 | 裁定 in/out/deferred |
| conditional | 仅在明确条件下适用 | 记录条件和失效规则 |
| not_applicable | 有证据证明不适用 | 记录原因和证据 |

每个 gap 使用稳定 ID，关联 scope、claim、业务对象、evidence、priority、owner、needed decision、status 和 resolution ref。技术实现细节缺失不属于 BP gap。
