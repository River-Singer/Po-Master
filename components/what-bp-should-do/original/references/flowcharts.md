# Business Process Diagrams

只表达业务流程、业务角色、人工/逻辑系统责任边界、业务状态和异常后果。图是业务语义视图，不是技术架构或调用设计。

## Process IR

复杂流程先建立：

```yaml
process_id: PROC-...
title: ...
scope_ids: []
actors: []
start_trigger: ...
end_outcome: ...
nodes:
  - {id: STEP-..., actor_id: ACTOR-..., action_id: ACTION-..., state_ids: []}
edges:
  - {from: STEP-..., to: STEP-..., condition_rule_id: RULE-...}
failures: []
business_exceptions: []
evidence_refs: []
```

## Gate

- 有明确业务开始和结束。
- 每个节点有 actor、业务动作和可追溯 ID。
- 正常、分支、异常和取消路径都有业务归宿。
- 判断条件引用真实规则；不得编造。
- 人工、组织和逻辑系统责任边界清楚。
- 候选路径与 approved baseline 分开。
- 不表达路由、页面跳转、API 调用、代码组件、部署或数据表。

可从 IR 渲染 Mermaid/PlantUML，但 IR 与六维状态、证据和版本保持一致。
