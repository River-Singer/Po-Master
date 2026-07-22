# Background Discovery

先理解业务背景，再映射事实。把结果写入 `outputs/bp/10_working/01_background-card.yaml`；不要生成额外人类报告。

## 执行

1. 预读全部已登记材料，形成带证据和置信度的初步画像。
2. 只追问会改变业务范围、语义、权责或裁决路径的未知项。
3. 由有权业务角色确认或修正画像。
4. 记录 Background Card 版本、状态、证据和未知项。
5. 未达到门禁时降级输出，不用常识补全。

## 最小问题

- 这是什么业务、解决什么问题、预期什么业务结果？
- 主业务域、协同域、核心对象和上下游是什么？
- 业务从什么事件开始，到什么结果结束？
- 本期范围、明确非范围和延期范围是什么？
- 谁参与、谁负责、谁有规则/范围/风险裁决权？
- 当前流程、目标流程、人工边界和逻辑外部系统边界是什么？
- 业务量、周期、高峰、地域、组织和工作环境约束是什么？
- 哪些制度、合同、签署记录或数据样本具有最高权威？
- 当前蓝图阶段、目标读者和发布日期是什么？

## Background Card

至少记录：

```yaml
background:
  project_id: PROJECT-...
  business_domain: ...
  collaborating_domains: []
  problem_statement: ...
  desired_outcomes: []
  scope_ids: []
  in_scope: []
  out_of_scope: []
  deferred: []
  actors: []
  business_objects: []
  process_boundary: {start: ..., end: ...}
  upstream: []
  downstream: []
  external_system_expectations: []
  volume_and_timing: []
  work_environment_constraints: []
  authoritative_sources: []
  accountable_owners: []
  open_questions: []
```

`external_system_expectations` 只描述业务目的、交换语义、方向、时效和责任方；不描述 transport 实现。

## 门禁

| 级别 | 条件 | 允许动作 |
| --- | --- | --- |
| B0 | 背景未知 | 摘要来源并提问 |
| B1 | 域和问题初步明确 | 初步分类，不发布结论 |
| B2 | 范围、对象、流程边界和裁决人基本明确 | 建 claim 与覆盖度 |
| B3 | Background Card 有确认记录 | 构建正式业务候选模型 |
| B4 | 背景已批准且版本化 | 发布业务基线和分析变更影响 |

以下任一未知时不得发布正式蓝图：主业务域、核心问题、范围、流程边界、业务裁决人、权威来源。业务量或工作环境未知时保留 gap，不得转化为技术设计假设。

背景变化必须生成变更影响项，重新检查 scope、claim、流程、规则、状态、权责、业务验收和已发布版本。
