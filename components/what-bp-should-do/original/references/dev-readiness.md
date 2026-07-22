# Business Readiness Gate

文件名为兼容保留；本契约只判定业务蓝图是否足以发布和供下游消费，不判定任何技术端 readiness。

## 结论

每个 scope 输出：

```yaml
scope_id: SCOPE-...
business_readiness: ready | conditional | blocked
baseline_ids: []
candidate_ids: []
blocking_gap_ids: []
condition_ids: []
owner: ...
evaluated_at: ...
```

## `ready`

仅当范围、目标、参与者、流程边界、关键规则/状态、权责、业务异常、业务验收、authority 和必要批准均完整且无阻断冲突。

## `conditional`

仅用于可由业务 owner 接受的非红线缺口。必须记录 owner、scope、业务后果、补偿措施、失效条件、到期时间和关联 ID。安全、授权、合规与数据完整性语义不清不得放行。

## `blocked`

以下任一成立即 blocked：范围或裁决人未知、关键规则/状态冲突、权责不清、业务验收不可观察、红线语义缺失、批准/生效证据不足、来源与版本不可信。

`business_readiness=ready` 只表示权威业务输入可交给下游继续分析；不表示设计、开发、接口、代码或测试已就绪。
