# Business Definition of Complete

`coverage_status` 只按业务语义字段计算。全齐为 `complete`，部分为 `partial` 并列缺字段，完全没有为 `missing`。

## 必填业务语义

- **背景/范围**：问题、目标、成功指标、scope、非范围、延期、owner、authority。
- **参与者/权责**：actor、目标、职责、决定权限、可执行业务动作和权限边界。
- **流程**：目标、触发、前置、开始/结束、参与者、正常/分支/异常路径、输入/输出、规则、状态变化、人工/外部责任边界。
- **场景**：actor、context、trigger、precondition、action、business outcome、failure、postcondition。
- **规则**：目的、范围、触发、输入语义、判断、结果、例外、owner、authority、版本和生效条件。
- **状态**：业务对象、含义、进入/退出条件、允许动作、责任角色、迁移、回退、异常和终止语义。
- **业务对象**：含义、业务标识、关键属性语义、关系、ownership、生命周期、质量和保留约束。
- **权限/审计**：业务权力、可见/可操作语义、责任、审计事件和合规依据。
- **外部期望**：业务目的、责任方、交换语义、方向、时效、失败后果和补偿责任；不含 transport 设计。
- **业务验收**：可观察的业务前置、动作、结果、异常结果、关联 scope/rule/process 和确认 owner。

## 使用

1. 先根据 scope 和 applicability 选择必填集合。
2. 对每个稳定 ID 检查字段并记录缺失项。
3. 把缺失、模糊、冲突和无证据项写入 gap register。
4. 聚合为 `07_business-readiness.yaml`；不推导技术实现就绪。
5. 即使所有字段齐全，证据或审批不足仍不能进入 approved baseline。
