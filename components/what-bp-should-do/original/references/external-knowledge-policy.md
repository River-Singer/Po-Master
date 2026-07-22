# External Knowledge Policy

默认禁止用外部知识补项目事实。外部知识只能用于方法、问题维度和明确隔离的建议。

## Allowed

- 解释通用业务分析方法；
- 提醒可能的风险维度；
- 生成访谈问题或候选选项；
- 形成标记为 `REC-` 的非项目事实建议。

## Forbidden

- 补业务规则、公式、口径、字段语义、权限、审批、业务量或验收结论；
- 推断本项目范围、状态、批准或生效；
- 把行业惯例写入 approved baseline；
- 用外部资料设计页面、API transport、代码或物理数据结构。

所有外部内容记录来源、日期和用途，并保持 `evidence_status=inferred` 或 recommendation 身份。只有项目 authority 的正式决定才能将相关业务语义纳入基线。
