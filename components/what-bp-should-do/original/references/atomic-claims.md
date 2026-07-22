# 原子 Claim

以不可再分的业务陈述为最小单位。先拆 claim，再分类；不要按段落粗略归档。

## 业务分类

- 背景：`background`、`goal`、`metric`、`scope`、`out_of_scope`
- 参与方：`actor`、`responsibility`、`authority`
- 业务语义：`object`、`action`、`precondition`、`rule`、`state`、`permission`
- 运行方式：`process`、`trigger`、`context`、`failure`、`exception`、`side_effect`
- 治理：`audit`、`volume`、`business_acceptance`、`policy`、`constraint`
- 边界：`capability_need`、`external_system_expectation`
- 管理：`risk`、`assumption`、`dependency`、`gap`、`decision`、`recommendation`

`solution_request` 只表示来源提出了某种实现建议。继续追问目标、场景和业务后果，不把建议提升为正式设计。

## Schema

```yaml
- claim_id: CLM-...
  source_ref: DOC-...#section
  raw_span: "来源原文片段"
  normalized_claim: "不改变原义的原子陈述"
  claim_types: [rule]
  semantic_ids: [RULE-...]
  scope_ids: [SCOPE-...]
  coverage_status: partial
  evidence_status: documented
  applicability: required
  maturity: discovery
  approval_state: pending_review
  effective_state: not_effective
  evidence_refs: [E-...]
  candidate_or_baseline: candidate
  questions: []
```

## 规则

1. 保留 `raw_span` 和精确来源定位。
2. 一个 claim 可以有多个类型和多个业务语义关联。
3. AS-IS、TO-BE、候选建议和正式决定必须拆成不同 claim。
4. 无来源使用 `unsupported`；AI 推导使用 `inferred`；来源冲突使用 `conflicting`。
5. 只有正式业务确认、批准或生效记录能推动状态跃迁。
6. 不为 claim 添加页面、API transport、代码或物理数据字段。
7. 每个 claim 必须进入业务语义模型、缺口/冲突、决定记录或“未采用及原因”之一。

示例：来源称“经理审核后财务才能处理”，至少拆为角色责任、前置条件、业务规则和流程顺序四条 claim；不要把它压成一个段落摘要。
