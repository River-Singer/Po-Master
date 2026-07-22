# Blueprint Intake 与 BP 反馈闭环

在执行蓝图接入、技术冲突反馈、BP 回复或 Conditional Ready 审核时，使用
`scripts/manage_blueprint_feedback.py`。所有机器文档采用 JSON-compatible YAML：文件扩展名可为
`.yaml`，内容必须是严格 JSON。

## 权威边界

- 唯一业务输入是 `document_type=bp-blueprint`、`authority=bp-owner` 的版本化结构化蓝图。
- Frontend 只复制蓝图的 `semantic_model` 与六维状态，不读取访谈、聊天或回复表补造业务事实。
- 原始对话和批量回复只进入 feedback register 的 `answered-pending-normalization`；`decision_ref` 保持空值。
- 只有完整新蓝图或通过 base version/hash、owner、approval、affected IDs 校验的正式
  `blueprint-decision-delta` 才能成为后续编译依据。
- 正式 delta 作为 `00_input/decision-deltas/` 下的叠加层保存，不就地改写 baseline；受影响 ID
  必须使依赖派生物失效并等待重新编译。

## 固定顺序

1. `intake`：接收正式 BP 蓝图，计算源文件 SHA-256，生成只读 baseline。
2. 完成静态技术审计，并把 `technical-assessment.audit_complete` 设为 `true`。
3. `compile-feedback`：一次性生成完整 register、`feedback-list.md` 与批量回复模板。
4. 用户查看完整清单后选择 `dialog` 或 `batch`。两种模式只更新同一个 register。
5. `dialog-next` 每次只返回依赖已满足的一题；`dialog-answer` 只能回答该题。
6. `batch-import` 一次检查 unknown、duplicate、invalid、missing、conflicting；任一错误都不写入。
7. 将原始回答交回 BP 权威流程；用 `accept-delta` 验证并保存 BP 发布的正式决定增量，同时生成相邻 `<stem>.accepted-receipt.yaml` 并回写同一 register。
8. `validate-exceptions` 校验 Conditional Ready。安全、授权、合规、数据完整性歧义永不豁免。

所有写命令默认 dry-run。先审阅 JSON 计划，再显式追加 `--confirm`。目标文件通过同目录暂存后
原子替换；验证失败时不写目标。

## 最小输入形状

BP 蓝图源：

```json
{
  "schema_version": 1,
  "document_type": "bp-blueprint",
  "authority": "bp-owner",
  "blueprint": {
    "id": "BP-ORDER",
    "version": "1.0.0",
    "issued_by": "product-owner",
    "issued_at": "2026-07-15T08:00:00+08:00",
    "approval_state": "approved",
    "effective_state": "effective"
  },
  "scope_ids": ["PROC-ORDER"],
  "inherited_statuses": [],
  "semantic_model": {}
}
```

实际输入中的 `scope_ids`、`inherited_statuses` 与 `semantic_model` 必须非空；示例仅展示字段位置。
`inherited_statuses` 的每条记录必须保留 BP 六维状态：`coverage_status`、`evidence_status`、
`applicability`、`maturity`、`approval_state`、`effective_state`。

需要 BP 裁决的 assessment 必须提供稳定 `id`、依赖、业务场景、业务后果、2–5 个可行选项、
推荐项及理由、影响 ID、readiness 影响和风险域。纯工程选择使用
`disposition=engineering-decision`，不得混入 BP 反馈清单。

正式 delta 必须包含 `delta.id/version/base_blueprint_version/base_blueprint_sha256/owner/approved_at/
approval_state/approval_ref/affected_ids/changes/exceptions/supersedes`。每个 change 用
`resolves_feedback_ids` 追溯所解决的问题；空列表必须显式保留。

产品工程编译器拒绝任何裸 delta。它必须加载 `accept-delta` 生成的相邻或显式 receipt，并重新校验 canonical delta SHA-256、base hash、BP authority、owner、approval reference/time 与 supersedes；移动或改写 delta 后旧 receipt 自动失效。

Conditional Ready exception 必须包含 owner、scope、business consequence、compensation、带时区的
expiry、invalidation conditions 和 approval reference。到期、失效、撤销或红线例外不能放行任何 gate。
