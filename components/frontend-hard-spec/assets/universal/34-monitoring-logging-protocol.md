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

## MUST NOT

- MUST NOT 记录 token、密码、敏感原值或完整文件。
- MUST NOT 仅用 console 作为生产监控。
- MUST NOT 捕获后静默吞错。
- MUST NOT 公开部署 source map。

## SHOULD

- SHOULD 关联用户操作、请求和异步任务 TraceId。
- SHOULD 控制采样并防止告警风暴。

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

## Examples

### 内容示例，可删除

系统错误展示 TraceId，监控记录同一 TraceId、版本和页面，但不记录输入原值。

## Anti-patterns

生产只打印 console.error，用户截图是唯一定位依据。

## Ownership

平台 Owner 维护 SDK，模块 Owner 维护上下文，安全 Owner 审核数据字段。

## Change Policy

事件 schema、采样、保留和 source map 策略变化必须评审隐私、成本和可诊断性。
