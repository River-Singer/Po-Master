# 按目录层测试矩阵

## 总原则

不是每个文件都需要同一种测试。测试类型取决于该层的职责、失败影响和变化频率。

| 层 | 主要风险 | 首选测试 | 补充测试 | 不应只依赖 |
|---|---|---|---|---|
| app | 装配失败、路由/Provider 顺序错误 | 集成测试 | E2E、启动冒烟 | 纯快照 |
| platform | 认证、权限、全局状态、连接生命周期 | 单元 + 集成 | 契约、E2E | 页面点击 |
| api | 契约、错误、超时、取消、序列化 | 单元 + 契约 | 集成 | 真实后端 E2E |
| domains | 业务规则、模型、adapter、状态 | 单元 + 领域集成 | 组件、契约 | 仅页面 E2E |
| features | 跨领域流程、状态机、回滚 | 集成/组件 | E2E | 单个函数覆盖率 |
| shared | 无业务组件、hooks、utils | 单元/组件 | a11y、视觉 | 全局 E2E |
| pages | 路由参数、数据状态、页面装配 | 页面集成 | E2E | 大量细碎单元测试 |
| generated | 生成漂移、手工修改 | 生成校验 + typecheck | Schema diff | 手工用例 |
| deployment | 路由、静态资源、代理、缓存 | HTTP/浏览器冒烟 | 预发布 E2E | 本地 dev server |

## app

检查：

- 应用能在最小依赖下挂载；
- Provider/插件注册顺序正确；
- Router、Pinia/Store、Query Client 和错误边界已装配；
- 启动配置缺失时有明确错误；
- 全局菜单与路由 registry 一致；
- 不包含具体 domain 业务规则。

建议测试：

- 应用启动集成测试；
- 路由表生成测试；
- 未授权入口和 404；
- 全局错误边界；
- 至少一条应用级 E2E。

## platform

适用于 auth、permissions、router、query、config、telemetry、workers、storage、notifications、errors。

必须覆盖：

- 登录态恢复、过期、退出；
- 401 并发只触发一次恢复流程；
- 403 与权限快照变化；
- runtime config 缺失、非法和切换；
- query 取消、缓存失效、重试和重复请求；
- SSE/WebSocket 建立、断开、重连和组件卸载；
- telemetry 不泄露敏感数据；
- storage 版本迁移和损坏恢复。

## api

必须覆盖：

- base URL、headers、credentials；
- 请求/响应拦截器；
- DTO 序列化和反序列化；
- decimal-string、日期、枚举、nullable 字段；
- 400/401/403/404/409/422/429/5xx；
- timeout、abort、retry、idempotency；
- 错误响应归一化；
- OpenAPI/Schema 契约；
- 不泄露 token 和秘密。

使用 mock server 时，mock 必须由契约或集中 fixture 驱动，不能在每个页面独立伪造返回结构。

## domains

### rules/calculation

- 纯函数；
- raw value 断言；
- 边界、零值、负值、空值、极值；
- 精度、舍入、单位和顺序；
- 错误输入；
- 与后端权威结果的黄金样本/契约一致性。

### api/adapters

- generated DTO 到 domain model 的转换；
- 字段缺失、兼容旧版本、枚举未知值；
- 错误码到领域错误；
- 不在 adapter 中复制业务规则；
- transitional wrapper 有明确退役条件。

### stores/composables

- 初始、加载、成功、空、失败、重试状态；
- 并发与竞态；
- 缓存失效；
- 组件卸载和请求取消；
- 派生状态与副作用。

### components/pages

- 领域语义渲染；
- 重要操作和权限；
- 输入输出 contract；
- 不直接访问 platform 内部实例。

## features

适用于跨领域用例，如导入导出、异步任务、保存视图、分析工作台、版本差异、审批流。

建议用“状态机式场景”测试：

```text
idle → validating → submitting → queued → running → success
                              ↘ failed → retry
                              ↘ cancelled
```

必须覆盖：

- 多 domain 数据协作；
- 重复提交和幂等；
- 部分成功与回滚；
- 长任务进度、中断、恢复；
- 权限和数据版本冲突；
- 用户离开和再次进入。

## shared

必须保证无业务语义。

测试：

- props/slots/events；
- keyboard/focus；
- aria/name/label；
- loading/disabled/error；
- 不同数据量和长文本；
- 稳定 DOM contract，避免对内部实现过度断言。

若组件名称或 props 出现 BOM、成本、权限、SSO、报表等领域词，应重新判断是否错误进入 shared。

## pages

页面测试聚焦装配，不重复测试所有底层实现：

- route params/query；
- 页面加载状态；
- 数据到 UI 的连接；
- 列表到详情；
- 刷新与返回；
- 权限拒绝；
- 重要交互；
- 关键页面使用 E2E 证明真实浏览器行为。

### 控件数据流

前端控件的数据链跨越 `pages/features/domains/api/platform`，因此静态审计必须保留跨层源码锚，不能只在页面组件中寻找事件名。对确认范围内的 input/select/switch/button/table action/pagination/sort，至少检查：

- 控件事件能解析到 handler/action；
- 输入或选择值被 state/transform 消费；
- 提交载荷包含对应值，且没有硬编码替代或显示值/提交值分叉；
- transport/storage/effect 的响应、错误和 loading 能回填状态；
- 结果状态被 template/JSX 实际消费并形成 rendered feedback；
- 动态分派、跨边界封装和真实浏览器事实进入 unknown/runtime confirmation，不推断通过。

静态结果归 `ARCH / CONTROL_DATA_FLOW_STATIC`。真实请求、服务端持久化、刷新读回、组件库内部事件和最终可见性归 `SMOKE`/`BUSINESS / CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION`。具体计数与证据契约见 `control-data-flow-audit.md`。

## generated

- 根据 Schema 可重复生成；
- CI 中检查生成后 Git 无差异；
- 生成目录不手改；
- 生成物通过 api/domain adapter 使用；
- Schema 变化触发受影响调用方测试。

## 复杂可编辑表格

至少覆盖：

- 虚拟滚动、固定列、横纵滚动；
- 编辑进入、提交、取消；
- 单元格和行级校验；
- 批量粘贴、导入、导出；
- 排序筛选后编辑对象不串行；
- 版本冲突；
- 未保存提示；
- 计算预览和后端落库结果一致；
- 大数据量下交互可用。
