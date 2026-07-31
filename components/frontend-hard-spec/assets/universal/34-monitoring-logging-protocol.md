---
id: master:monitoring-logging-protocol
priority: P2
criticality: advisory
injection_mode: always
stages: [prepare, implement, check, release]
triggers: []
must:
  - 采集运行错误、Promise rejection、资源失败、接口错误和白屏
  - 日志包含版本、环境、页面、操作、TraceId、浏览器和时间
  - source map 与版本对应且受权限保护
  - 日志字段脱敏并限制请求/响应摘要
  - 关键错误率和白屏率有告警、聚合和 Owner
must_not:
  - 记录 token、密码、敏感原值或完整文件
  - 仅用 console 作为生产监控
  - 捕获后静默吞错
  - 公开部署 source map
  - 把用户标识、PII、认证信息或业务原值放入 Trace Context、breadcrumb 或高基数字段
scope_hint:
  - 发布
  - 监控告警
  - 错误日志
  - 导入导出
  - 长连接与 Worker
---
# 34 监控与日志协议

## Scope

P2。定义前端错误、白屏、接口、性能、版本、用户路径和日志脱敏。

## Non-Scope

不替代后端审计和业务埋点，不允许监控收集权限外数据。

## Terms

- Error Event：可定位的运行失败记录。
- Breadcrumb：错误前的受控操作路径。
- Source Map：映射压缩代码到源代码的受控文件。

## MUST

- 采集运行错误、Promise rejection、资源失败、接口错误和白屏。
- 日志包含版本、环境、页面、操作、TraceId、浏览器和时间。
- source map 与版本对应且受权限保护。
- 日志字段脱敏并限制请求/响应摘要。
- 关键错误率和白屏率有告警、聚合和 Owner。
- 监控事件 schema、版本、采样、用途、保留期限和删除策略必须明确；遥测发送失败不得阻断应用主流程。
- 真实用户性能数据必须携带可控的页面类别、设备类别、应用版本和指标版本，不得以完整 URL、DOM 文本或用户输入作为维度。

## MUST NOT

- MUST NOT 记录 token、密码、敏感原值或完整文件。
- MUST NOT 仅用 console 作为生产监控。
- MUST NOT 捕获后静默吞错。
- MUST NOT 公开部署 source map。
- MUST NOT 把用户标识、PII、认证信息或业务原值放入 Trace Context、breadcrumb 或高基数字段。

## SHOULD

- SHOULD 关联用户操作、请求和异步任务 TraceId。
- SHOULD 控制采样并防止告警风暴。
- SHOULD 在启用分布式追踪时遵循 W3C Trace Context，并验证跨来源边界的头部传播和信任策略。

## Contract

```text
EventType, AppVersion, Environment, Page, Operation,
TraceId, ErrorCode, SafeContext, Timestamp, Owner
```

## Checklist

- [ ] 错误和白屏可定位。
- [ ] 版本与 source map 对应。
- [ ] 日志无敏感信息。
- [ ] 告警和 Owner 明确。
- [ ] schema、版本、采样、保留和删除策略明确。
- [ ] 遥测故障不影响主流程，Trace Context 不携带敏感数据。

## Examples

### 内容示例，可删除

系统错误展示 TraceId，监控记录同一 TraceId、版本和页面，但不记录输入原值。

## Anti-patterns

生产只打印 console.error，用户截图是唯一定位依据。

## Ownership

平台 Owner 维护 SDK，模块 Owner 维护上下文，安全 Owner 审核数据字段。

## Change Policy

事件 schema、采样、保留和 source map 策略变化必须评审隐私、成本和可诊断性。
