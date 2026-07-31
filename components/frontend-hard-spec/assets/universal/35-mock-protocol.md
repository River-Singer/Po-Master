---
id: master:mock-protocol
priority: P2
criticality: advisory
injection_mode: always
stages: [prepare, implement, check, release]
triggers: []
must:
  - Mock 字段符合正式接口契约
  - 覆盖 success、empty、large、slow、timeout、permission、conflict、error 和 partial success
  - Fixture 使用稳定 id、时间和有种子的生成器
  - Mock 通过统一环境开关启停，生产默认关闭
  - 真实接口接入后保留测试 Mock 并删除临时错误结构
must_not:
  - 只 Mock 成功小数据
  - 用 Mock 推导正式字段和规则
  - 在业务组件写 Mock 分支
  - 生产默认启用 Mock
  - 页面各自启动独立 mock 体系
scope_hint:
  - API
  - 契约 Mock
  - 异常与大数据模拟
---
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
- 内联 mock 必须标记 `TODO(backend-ready)`，指向目标后端端点或正式 contract 章节。
- 内联的聚合计算（如成本、KPI、金额汇总）必须标注为 mock-only，不得与金额精度协议冲突。
- 尚未迁移到统一测试目录的内联 mock 允许临时保留，但必须按变更治理协议登记并设定到期复查。

### 场景矩阵

每个核心接口至少提供：

```text
success, empty, large-data, slow, timeout,
401, 403, 409, 422, 429, 500, partial-success
```

异步任务增加 pending、running、success、failed、cancelled；实时消息增加断线、重连、重复、乱序和降级轮询。

SSO/权限 mock 至少包含 login-success、login-failed、session-expired、permission-version-changed、field-denied、export-denied。

### 可重复性

- MUST NOT 在 mock 数据中使用 `Math.random()` 或当前日期。
- 大数据通过有种子的生成器产生。
- 大数据 fixture 覆盖宽字段、长标识、空值、极值金额、未知枚举、无权限字段、脱敏字段和导出边界。
- mutation mock 模拟幂等、版本冲突和字段错误。

## MUST NOT

- MUST NOT 只 Mock 成功小数据。
- MUST NOT 用 Mock 推导正式字段和规则。
- MUST NOT 在业务组件写 Mock 分支。
- MUST NOT 生产默认启用 Mock。
- MUST NOT 页面各自启动独立 mock 体系。
- MUST NOT 用“全权限管理员”作为唯一 mock 用户。
- MUST NOT 用少量固定数据代表宽表、报表、导入和导出性能。

## SHOULD

- SHOULD 由契约生成类型和基础场景。
- SHOULD 模拟幂等、409、429、断线和任务状态。
- SHOULD 建立统一 `tests/mocks/`、`tests/fixtures/`、`tests/scenarios/` 目录并逐步消除内联 mock。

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
- [ ] 内联 mock 有 `TODO(backend-ready)` 标注。
- [ ] 聚合计算标注为 mock-only。

## Examples

### 内容示例，可删除

同一接口提供 normal、empty、409 和 slow 场景，组件测试通过 scenario id 切换。

## Anti-patterns

页面内写死假数组，字段与后端完全不同，联调时才重写页面。

开发时只用全权限用户和 20 行成功数据，导致上线后普通用户看不到列、导出 403、大表格滚动卡死。

## Ownership

契约 Owner 负责 schema，前端/QA 维护场景，平台 Owner 维护启停基础设施。

## Change Policy

契约变化必须同步 Mock；删除场景前确认无测试依赖。
