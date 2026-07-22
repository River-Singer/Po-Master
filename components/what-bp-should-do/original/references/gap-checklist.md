# Business Gap Checklist

先检查是否存在，再按 `definition-of-complete.md` 检查字段是否完整。

## 检查维度

- 背景、问题、目标、指标、范围与非范围。
- actor、责任、authority 和决定路径。
- AS-IS/TO-BE 流程边界、正常/分支/异常路径。
- 业务对象、动作、前置、规则、状态和失败语义。
- 权限语义、审计、合规、业务量和工作环境约束。
- 外部参与方/系统的逻辑责任和业务交换期望。
- 业务验收、风险、假设、依赖和未决决定。
- 来源、版本、批准、生效和 supersedes。
- 每个发布结论的证据与每个输入片段的归宿。

## 输出

每个问题记录 gap ID、类型、scope、关联稳定 ID、当前证据、业务后果、优先级、owner、所需决定和状态。不得用页面、API、代码或物理设计缺失作为 BP gap。

聚合结果只计算 business readiness：

- `ready`：业务语义和 authority 足以发布；
- `conditional`：存在正式、有效、非红线业务 exception；
- `blocked`：关键业务语义、证据或决定不足。
