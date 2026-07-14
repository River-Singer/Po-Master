# 40 埋点协议

## Scope

P2。定义用户行为和关键业务动作的事件名、字段、上报时机、去重和隐私边界。

## Non-Scope

不替代错误监控和后端审计，不允许收集未批准敏感数据。

## Terms

- Event Schema：事件名和字段契约。
- OperationId：关联 attempt/result 的操作标识。
- Deduplication Key：防止重复上报的键。

## MUST

- 事件使用稳定 key，不使用显示文案。
- 定义公共字段、业务白名单、触发时机和去重。
- attempt 与 result 通过 OperationId 关联。
- 页面重渲染、自动刷新和重试不得误记为用户操作。
- 敏感字段、搜索原文和业务原值默认不上传。
- 新事件有 Owner、用途和保留策略。

## MUST NOT

- MUST NOT 同一行为多次上报或多名称。
- MUST NOT 页面自行扩展不受控公共字段。
- MUST NOT 用埋点代替审计。
- MUST NOT 上报权限外数据。

## SHOULD

- SHOULD 通过 typed analytics client 和 schema 校验。
- SHOULD 监控事件质量、丢失和重复率。

## Contract

```text
EventName, Trigger, CommonFields, BusinessFields,
OperationId, DedupKey, PrivacyClass, Owner, Retention
```

## Checklist

- [ ] 名称和字段稳定。
- [ ] 时机与去重正确。
- [ ] 隐私边界通过。
- [ ] Owner 和用途明确。

## Examples

### 内容示例，可删除

用户点击导出记录 attempt，后台任务完成记录 result，两者共享 operation id。

## Anti-patterns

按钮组件和页面都上报点击，导致同一行为计数两次且字段不同。

## Ownership

数据/产品 Owner 定义用途，埋点平台 Owner 维护 schema，安全/隐私 Owner 审核字段。

## Change Policy

事件改名、字段语义和保留变化必须版本化并通知下游消费者。
