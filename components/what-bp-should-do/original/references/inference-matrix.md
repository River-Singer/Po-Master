# Inference Gate

AI 可以归纳和提出候选，不能把推断写成业务事实。

## Allowed as candidate

- 初步业务域分类；
- 可能的业务问题、风险和追问；
- 对来源内容的结构化归纳；
- 明确标记的业务改进选项。

## Never infer as baseline

- 业务规则、公式、口径、状态迁移和例外；
- actor 权限、审批人和责任范围；
- scope、优先级、风险接受、批准、生效或业务验收；
- 项目数据含义或外部系统责任；
- 页面/UI、API transport、代码和物理数据设计。

推断使用 `INF-`、`evidence_status=inferred`、`candidate_or_baseline=candidate`，并记录依据、需确认内容和业务 owner。只有正式确认/决定可推动其进入 baseline。
