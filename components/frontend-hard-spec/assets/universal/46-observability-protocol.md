# 46 可观测性协议

## Scope

P1。定义前端埋点、结构化日志、指标、链路追踪、真实用户监测（RUM）和告警的治理规则。

## Non-Scope

不替代后端审计、业务分析平台配置、基础设施容量监控；不决定具体 APM 厂商选型；不规定可视化报表设计。

## Terms

- Trace：一次端到端请求的因果链，由 trace-id 贯穿。
- Span：Trace 内的单个操作单元，记录开始/结束时间、父关系和元数据。
- RED 指标：Rate（请求率）、Errors（错误率）、Duration（耗时）。
- USE 指标：Utilization（资源利用率）、Saturation（饱和度）、Errors（错误率）。
- Breadcrumb：用户操作或状态变更的受控路径记录，用于错误上下文还原。
- RUM：Real User Monitoring，采集真实用户设备、网络、性能和交互指标。

## MUST

- 每个页面须声明 observability owner，负责埋点设计、日志字段、指标口径和告警阈值。
- 结构化日志必须包含：时间戳、级别、trace-id、页面、组件/动作、环境、版本、稳定的 message_id；禁止直接记录 token、密码、PII、完整请求/响应原值。
- 关键用户路径（入口页、主工作台、高频表单、导入导出、支付/审批链路）必须埋点；埋点事件必须包含：event_id、page_id、action_id（如适用）、trigger、timestamp、user_pseudo_id、会话ID、设备类别、应用版本。
- 核心性能指标必须采集首屏耗时、可交互时间、长任务、CLS、LCP、INP、JS 错误率、API 错误率；按页面类型、设备类别、网络条件分维度聚合。
- API 调用必须携带 trace-id；trace-id 必须在请求发起、后端处理、响应、前端错误日志中保持一致，并进入 breadcrumb。
- 错误与异常必须分类记录：JS 运行时错误、Promise rejection、资源加载失败、API 错误、白屏/根组件渲染失败；每类须映射到 UI 状态和恢复策略（引用 `16-error-handling-protocol`）。
- 告警必须配置阈值、升级策略、负责人和静默窗口；禁止仅依赖用户报告或群内截图定位线上问题。
- 监控 SDK 初始化失败、遥测发送失败不得阻断应用主流程；采集策略（采样率、批大小、缓存、重试）必须显式配置并文档化。
- 埋点 schema、指标口径、日志字段、保留期限、删除策略和用途必须在项目级文档中明确；变更须走受控变更流程。

### 分层责任（按目录层级）

可观测性是架构期横切能力，按目录层级分担责任；每层有明确的检查点与禁止行为。层级划分与 `09-module-boundary-protocol` 一致。

- **app 层 — 启动与全局可观测性**：初始化日志/指标/追踪/RUM SDK；注册全局错误处理器和白屏检测；声明全局 trace 传播策略。MUST NOT 在应用入口无差别打印 console 日志替代生产遥测；MUST NOT 在全局错误处理器中吞错而不上报。
- **platform 层 — 状态与网络可观测性**：对全局状态库操作记录 mutation span 和状态体积指标；对 HTTP client 统一注入请求/响应拦截，输出 RED 指标和 trace-id。MUST NOT 在全局 store 中记录敏感字段或完整业务对象；MUST NOT 让每个业务请求自行决定 trace 头格式。
- **api 层 — 请求链路可观测性**：每个 API 请求生成/传播 trace-id；记录请求分类、耗时、错误码、重试次数；聚合 RED 指标。MUST NOT 在后端返回 401/403 时把 token 写入日志；MUST NOT 用 URL 或 DOM 文本作为高基数指标维度。
- **domain 层 — 计算与转换可观测性**：记录复杂计算/转换耗时、输入数据量级、异常分支；异步任务须记录开始/进度/完成/失败状态。MUST NOT 在 domain 层直接调用 UI  Toast/Alert 作为唯一观测手段；MUST NOT 对大数据集全量遍历而不记录性能指标。
- **feature 层 — 页面级可观测性**：按页面模板/业务场景声明 page-view 事件、关键动作漏斗、渲染态转换（loading/empty/error/partial）和性能预算对比。MUST NOT 同一动作重复埋点或多处定义同一 event_id；MUST NOT 在页面卸载前丢失未发送事件。
- **shared 层 — 组件与工具可观测性**：公共组件暴露 onTelemetry 钩子或统一事件名；工具函数（格式化、校验、文件处理）记录异常边界。MUST NOT 把组件内部调试日志作为正式埋点；MUST NOT 在共享库中硬编码业务页面事件 schema。

## MUST NOT

- MUST NOT 把用户标识、PII、认证信息、token、密码、银行卡号、完整文件内容放入日志、trace context、breadcrumb 或埋点属性。
- MUST NOT 仅用 console.log / console.error 作为生产环境唯一观测手段。
- MUST NOT 捕获异常后静默吞错或统一显示“出错了”而不记录上下文。
- MUST NOT 用完整 URL、DOM 文本、用户输入作为高基数指标维度。
- MUST NOT 在没有 trace-id 的情况下发起关键 API 请求。
- MUST NOT 在页面销毁、路由跳转、组件卸载时丢失未发送的遥测事件。
- MUST NOT 为每个页面/组件单独发明不兼容的埋点字段或日志格式。
- MUST NOT 把监控 SDK 初始化失败作为可忽略错误。

## SHOULD

- SHOULD 对核心用户旅程建立端到端漏斗（page-view -> action -> API -> success/error）。
- SHOULD 对真实用户性能指标按 p75/p95/p99 和分设备、分网络条件报告。
- SHOULD 在启用分布式追踪时遵循 W3C Trace Context，并验证跨来源边界的头部传播和信任策略。
- SHOULD 对告警配置可操作的运行手册链接和最近变更关联。
- SHOULD 将 observability 需求纳入 page-tech-spec §12 非功能需求与运行边界。

## Contract

```text
EventId, PageId, ActionId, Trigger, Timestamp, UserPseudoId, SessionId,
DeviceClass, AppVersion, TraceId, EventType, PayloadSchemaVersion
```

分层可观测性责任契约（按目录层级，与 `09-module-boundary-protocol` 层级一致）：

```text
Layer, Responsibility, CheckPoint, Forbidden
app, 启动与全局可观测性, SDK 初始化 + 全局错误 + 白屏 + trace 策略, console 替代生产遥测 / 吞错不上报
platform, 状态与网络可观测性, store mutation span + HTTP 拦截 RED + trace 传播, 记录敏感字段 / 请求自决 trace 格式
api, 请求链路可观测性, trace-id 生成传播 + 请求分类耗时 + RED 指标, 日志写 token / 高基数 URL/DOM 维度
domain, 计算与转换可观测性, 复杂计算耗时 + 数据量级 + 异步任务状态, UI Toast 唯一观测 / 全量遍历无指标
feature, 页面级可观测性, page-view + 动作漏斗 + 渲染态转换 + 性能对比, 重复埋点 / 卸载丢失事件
shared, 组件与工具可观测性, 公共组件 telemetry 钩子 + 工具异常边界, 调试日志当埋点 / 硬编码业务 schema
```

## Checklist

- [ ] 每页/关键组件/关键 API 的 observability owner 已指派。
- [ ] 结构化日志字段、级别、trace 关联和脱敏策略已确认。
- [ ] 核心性能指标（LCP/INP/CLS/FCP/JS 错误率/API 错误率）已定义并按页面类型/设备/网络分维度。
- [ ] 埋点事件 schema（event_id、page_id、action_id、trigger、timestamp、user_pseudo_id、session_id、trace_id）已统一。
- [ ] trace-id 在请求全链路中保持一致并进入日志/breadcrumb。
- [ ] 错误/异常分类映射到 UI 状态和恢复策略。
- [ ] 告警阈值、负责人、升级策略和运行手册已配置。
- [ ] 采样率、批大小、缓存、重试、保留期限和删除策略已显式文档化。
- [ ] 监控 SDK 初始化/发送失败不影响主流程。
- [ ] 分层可观测性责任已按 app/platform/api/domain/feature/shared 分担。

## Examples

### 内容示例，可删除

工作台打开时发送 `PAGE_VIEW.WORKBENCH`，携带 trace-id；点击导出按钮时发送 `ACTION.EXPORT:CLICK`，API 请求头携带同一 trace-id；后端处理完成后前端收到响应，记录 `API.EXPORT.DURATION` 和状态；导出失败时错误日志包含 trace-id 但不包含文件内容或用户敏感字段。

## Anti-patterns

生产环境仅靠 console.error 定位问题，用户截图是唯一定位依据。

每个页面各自定义不兼容的埋点字段，导致 funnel 无法跨页聚合。

错误处理只显示“系统繁忙”，不上下文、不记录 trace-id、不映射恢复策略。

把用户手机号/邮箱作为埋点属性维度，造成合规风险。

在应用入口同步初始化重型监控 SDK，导致首屏变慢且无超时降级。

## Ownership

Observability Owner 维护埋点 schema、指标口径和告警策略；页面 Owner 保证本页事件完整；平台 Owner 维护 SDK 和全局错误处理；安全 Owner 审核数据字段和脱敏策略。

## Change Policy

埋点 schema、日志字段、指标口径、采样率、保留期限和删除策略变更须评审隐私、成本、可诊断性和下游报表影响；新增关键用户路径须同步补充 observability 需求和验收证据。
