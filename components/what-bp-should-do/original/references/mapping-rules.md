# Claim → Business Semantic Model

把 claim 映射到业务语义，不映射到下游技术对象。

| Claim meaning | Business collection |
| --- | --- |
| 项目问题、目标、指标、范围 | Background Card / goals / capability_scopes / platform_constraints |
| 角色、组织、责任、裁决权 | actors / authorities / permissions |
| 触发、上下文、前置条件 | triggers / contexts / preconditions |
| 业务对象、动作、关系 | objects / actions / relations |
| AS-IS/TO-BE 步骤、分支、异常 | processes / failures |
| 规则、公式语义、状态迁移 | rules / states |
| 审计、业务量、业务验收 | audits / volumes / acceptances |
| 下游必须提供的业务能力 | capabilities |
| 外部参与方/系统业务期望 | external_system_expectations |
| 风险、假设、依赖、缺口 | gap/conflict register 与 decision register，不混入 semantic_model |

## Rules

1. 一个 claim 可映射多个业务 ID，但必须标 primary semantic owner。
2. AS-IS、TO-BE、candidate 和 approved baseline 分开存储。
3. 业务直接提出的实现形式先还原为目标、场景和业务后果。
4. 外部系统只映射业务目的、交换语义、方向、时效、责任和失败后果。
5. 不建立页面、路由、布局、UI 状态、API transport、代码或物理数据对象。
6. `modules` 仅表示业务能力分组；不得用它表达前端模块、代码目录或部署单元。

## Authority and conflict

优先顺序：当前有效正式制度/签署决定 > 有权 owner 确认 > 当前操作与可靠样本 > 一线陈述/历史草稿 > AI 推断。同等级冲突不得选边，进入 conflict register。更新来源只有在版本、范围、生效和 supersedes 明确时才能替代旧来源。

每次映射输出 `claim_id / semantic_ids / scope_ids / candidate_or_baseline / six statuses / evidence_refs / conflict_ids`，并参与双向追踪。
