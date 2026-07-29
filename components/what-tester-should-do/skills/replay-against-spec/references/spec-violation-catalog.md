# Spec 违规目录

本目录列出 `replay-against-spec` 在清单对照阶段应关注的违规类别。字段与 GUIDES-GOVERNANCE.md §3 及 spec 常见约束保持一致。

## 类别 A：`MUST NOT` / 禁止条款

Spec 里明确禁止某种代码/API/命名 pattern。抓取规则：

- 正则：`\bMUST NOT\b|\bMUST-NOT\b|\bDo not\b|\bDon't\b`；
- 中文：`禁止|不允许|不得|严禁|勿`；
- 段落终止：下一空行或下一 heading。

对每条抓到的 MUST NOT 段：

1. 记录来源 `file` + `line`；
2. 记录原文 `rule_text`；
3. 记录抓取正则 `matched_by`；
4. 主 agent 交叉核对 diff/repo 是否触发本条，输出 `verdict: hit|clear|ambiguous`。

## 类别 B：`MUST` / 必须条款

Spec 里明确要求某种代码/API/命名 pattern 存在。抓取规则：

- 正则：`\bMUST\b(?! NOT)`；
- 中文：`必须|应当|需要`（保守用词，避免误抓；仅在 heading-adjacent 段抓）。

对每条抓到的 MUST 段：

1. 记录来源 `file` + `line`；
2. 记录 `rule_text`；
3. 主 agent 判断代码是否实现：`implemented|missing_impl|ambiguous`；
4. 判断测试是否覆盖：`covered|uncovered|ambiguous`。

## 类别 C：action-responsibility matrix 一致性

对应 `outputs/frontend/10_planned/10_action-responsibility-matrix.yaml`。若存在，列出所有 action 条目并对照代码：

- action id 存在于 matrix + 代码 => `matched`；
- action id 存在于 matrix 但代码没有 => `missing_impl`；
- action 存在于代码但未登记 matrix => `matrix_absent`（由主 agent 补录 matrix）；
- matrix 不存在 => `matrix_not_found`（整个 checklist 跳过）。

## 类别 D：字段名 / 口径一致性（人工判断）

MVP 不做自动匹配。列表提示主 agent 检查：

- BP / spec 使用的字段名与代码是否一致（`default_value` vs `default_val`、`session_id` vs `sessionId` 等）；
- BP 声明的枚举值与代码 enum 是否一致；
- API endpoint 命名规范（例如 spec 说 “使用 body 传 sessionId 而不是 path”）。

由主 agent 手动 replay。

## 权威源

本目录与 `.trellis/spec/guides/GUIDES-GOVERNANCE.md` §3（禁写内容清单）语义一致：

- GUIDES-GOVERNANCE §3 管的是 **spec 里不能写什么**（`audit-spec-intrusion` 检测）；
- 本目录管的是 **代码里不能违反什么**（本 skill 检测）。

## 输出格式

见 [output-contract.md](output-contract.md)。
