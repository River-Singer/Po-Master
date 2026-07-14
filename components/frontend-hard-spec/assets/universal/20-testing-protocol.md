# 20 测试协议

## Scope

P1。定义类型、单元、组件、集成、E2E、视觉、可访问性和性能测试边界。

## Non-Scope

不替代验收门禁、业务 UAT 或生产监控。

## Terms

- Risk-based Testing：按变更风险和影响面选择测试。
- Contract Test：验证跨层 schema 和行为一致性。
- Regression Set：受公共变更影响的代表性场景集合。

## MUST

- 公共函数/组件、复杂表单、关键流程、权限和错误态必须测试。
- 页面覆盖 loading、empty、error、permission、normal 和大数据。
- 公共变更扩大到全部受影响调用方。
- 接口变化同步 contract、adapter、Mock 和页面测试。
- 测试必须稳定、可重复并断言用户可观察行为。

## MUST NOT

- MUST NOT 只测试成功场景。
- MUST NOT 只靠人工点页面验收公共变更。
- MUST NOT 为通过测试删除用例、降低断言或跳过风险状态。
- MUST NOT 让测试依赖随机时间和不稳定外部数据。

## SHOULD

- SHOULD 使用测试金字塔并保留少量高价值 E2E。
- SHOULD 自动生成受影响测试清单。

## Contract

```text
ChangeType, Unit[], Component[], Contract[], E2E[],
Visual[], Accessibility[], Performance[], Evidence
```

## Checklist

- [ ] 风险状态覆盖。
- [ ] 公共调用方回归。
- [ ] 契约与 Mock 同步。
- [ ] 测试稳定可重复。

## Examples

### 内容示例，可删除

表格壳变更同时测试列配置、固定列、横向滚动和不同表格类型。

## Anti-patterns

只测 API 200 和当前页面截图，忽略 403、409、空态和大数据。

## Ownership

实现者维护近层测试，QA 维护关键流程，公共能力 Owner 维护回归集。

## Change Policy

删除测试必须证明行为已删除或由等价测试覆盖；门禁测试降级需批准。
