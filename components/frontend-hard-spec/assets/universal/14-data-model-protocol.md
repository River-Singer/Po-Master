# 14 数据模型协议

## Scope

P1。定义 API DTO、Adapter、Domain Model、ViewModel、FormModel 和 RowModel 的分层。

## Non-Scope

不定义接口传输协议或具体业务公式，不允许模型层承担页面布局。

## Terms

- DTO：接口原始结构。
- Adapter：边界转换函数。
- Domain Model：稳定业务语义模型。
- ViewModel：面向展示或交互的模型。

## MUST

- 使用 `DTO -> Adapter -> Domain Model -> View/Form/Row Model` 链路。
- 明确类型命名、位置、Owner 和公开边界。
- 空值、未知枚举、日期、金额和单位在边界统一处理。
- 后端字段变化优先只影响契约和 adapter。
- adapter 有正常、空值、未知值和边界测试。

## MUST NOT

- MUST NOT 让 DTO 穿透公共组件、模板或列定义。
- MUST NOT 在页面重复字段转换和兜底。
- MUST NOT 使用万能对象代替类型。
- MUST NOT 在模型转换中隐藏正式业务计算。

## SHOULD

- SHOULD 使用 schema 校验外部数据。
- SHOULD 为未知枚举保留安全兜底和监控。

## Contract

```text
SourceDTO, Adapter, DomainModel, ConsumerModel,
NullPolicy, EnumPolicy, FormatPolicy, Owner
```

## Checklist

- [ ] 模型层次明确。
- [ ] 外部数据已校验转换。
- [ ] 组件只消费稳定模型。
- [ ] adapter 测试完整。

## Examples

### 内容示例，可删除

API 的 snake_case DTO 经 adapter 转成稳定 Domain Model，再生成表格 RowModel。

## Anti-patterns

模板直接访问后端字段并在多个单元格各自处理 null 和枚举。

## Ownership

API Owner 维护 DTO，领域 Owner 维护 Domain Model，前端模块 Owner 维护 adapter/ViewModel。

## Change Policy

模型字段变化必须说明兼容、迁移和受影响消费者；公共模型不得静默改语义。
