# Business Decision and Change Loop

任何答复先成为待规范化输入。只有 BP authority 发布的新蓝图或正式 decision delta 才能改变业务基线。

## Loop

1. 登记答复原文、来源、owner 和关联 gap/feedback ID。
2. 生成或更新 `DEC-`；校验决定权限、对象版本、范围、条件和批准。
3. 更新关联 claim，保留旧值和 supersedes。
4. 计算业务影响闭包：scope、流程、规则、状态、权责、对象、业务验收、gap 和 traceability。
5. 将受影响的旧派生结论标为 stale/superseded，重新计算业务完整性。
6. dry-run 新完整蓝图或 delta；验证 base version/hash 和 affected IDs。
7. confirm 后发布 delta 并生成 BP maintenance receipt；下游接入后在其所有权根生成 consumer acceptance receipt。

## Delta rules

delta 必须包含 authority、base blueprint version/hash、delta ID/version、owner、approval ref/time、affected IDs、changes、exceptions、supersedes、scope 和 resolution refs。重复、冲突、未知 ID、过期 base 或无批准的 delta 必须拒绝。

变更影响只描述业务语义及业务后果。下游根据新版本自行重新进行技术分析；BP 不改写下游设计。
