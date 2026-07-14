# 35 Mock 协议

## Scope

P2。定义后端未就绪或测试时的 Mock 来源、场景、契约校验和启停。

## Non-Scope

Mock 不定义正式业务规则，不替代接口契约和真实集成测试。

## Terms

- Fixture：稳定可复用的测试数据。
- Scenario：success、empty、error、timeout 等受控响应模式。
- Contract Mock：由正式 schema 生成或校验的 Mock。

## MUST

- Mock 字段符合正式接口契约。
- 覆盖 success、empty、large、slow、timeout、permission、conflict、error 和 partial success。
- Fixture 使用稳定 id、时间和有种子的生成器。
- Mock 通过统一环境开关启停，生产默认关闭。
- 真实接口接入后保留测试 Mock 并删除临时错误结构。

## MUST NOT

- MUST NOT 只 Mock 成功小数据。
- MUST NOT 用 Mock 推导正式字段和规则。
- MUST NOT 在业务组件写 Mock 分支。
- MUST NOT 生产默认启用 Mock。

## SHOULD

- SHOULD 由契约生成类型和基础场景。
- SHOULD 模拟幂等、409、429、断线和任务状态。

## Contract

```text
Endpoint, ScenarioId, RequestMatch, ResponseSchema,
Delay, Error, FixtureSeed, ContractVersion
```

## Checklist

- [ ] 契约一致。
- [ ] 非理想态完整。
- [ ] 数据稳定可重复。
- [ ] 生产安全关闭。

## Examples

### 内容示例，可删除

同一接口提供 normal、empty、409 和 slow 场景，组件测试通过 scenario id 切换。

## Anti-patterns

页面内写死假数组，字段与后端完全不同，联调时才重写页面。

## Ownership

契约 Owner 负责 schema，前端/QA 维护场景，平台 Owner 维护启停基础设施。

## Change Policy

契约变化必须同步 Mock；删除场景前确认无测试依赖。
