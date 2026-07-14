# Inference Gate（禁止推断矩阵 + AI 输出权限表）

> Evidence Gate 管"有没有证据"；**Inference Gate 管"这类内容允不允许推断"**——即便 AI 能猜到，有些内容也只允许列待确认/候选，不允许写成正式结论。抑制"AI 太热心，帮忙补齐"。

## 一、禁止推断矩阵

| 内容 | 允许推断？ | 允许的输出 |
| --- | --- | --- |
| 业务域初步分类 | ✅ 可以 | 标"初步判断" |
| 用户可能关注点 | ✅ 可以 | 深挖建议（附录 F/G） |
| 流程可能存在异常 | ✅ 可以 | 访谈问题 |
| 业务规则 | ❌ 不可以 | 只能列待确认 |
| 计算公式 | ❌ 不可以 | 只能列公式骨架 / 变量问题 |
| 审批人 | ❌ 不可以 | 待确认 |
| 权限范围 | ❌ 不可以 | 待确认 |
| 数据字段 | ❌ 不可以 | 候选字段，不进正式字典 |
| 接口字段 | ❌ 不可以 | 接口需求候选 |
| 审批结果 | ❌ 不可以 | 仅依正式记录 |
| 验收结论 | ❌ 不可以 | 需验收证据 |
| 上线状态 | ❌ 不可以 | 需正式发布记录 |

> 一句话：**给建议 ≠ 写正式设计**。AI 可说"【建议】行业常见做法是公式配置化"，但不得写"系统采用可配置公式引擎"（除非已确认）。

## 二、AI 输出权限表（output_permissions）

Agent 生成每类内容前，检查权限：

```yaml
output_permissions:
  # 允许
  summarize_existing_content: true
  normalize_language: true
  classify_business_domain: true_with_inference_label   # 可推断但须标推断
  generate_questions: true
  propose_options: true_with_suggestion_label           # 给选项但标建议

  # 禁止
  invent_business_rule: false
  invent_formula: false
  invent_data_field: false
  invent_interface_contract: false
  invent_approver: false                # 审批人（矩阵禁止）
  invent_permission_scope: false        # 权限范围（矩阵禁止）
  invent_go_live_status: false          # 上线/生效状态（矩阵禁止）
  mark_business_confirmed: false       # 见 approval-and-effectiveness.md
  mark_review_approved: false
  mark_acceptance_passed: false
  use_external_data_as_project_fact: false   # 见 external-knowledge-policy.md
  # 兜底：本矩阵中所有 ❌ 项的生成权限默认为 false，未列尽的禁止项同样不得生成。
```

## 三、"给建议"与"写入正式设计"是两种权限

| 动作 | 权限 | 标签 |
| --- | --- | --- |
| 给优化建议 | 允许 | `【建议】`(REC-xxx) |
| 提候选字段/接口需求 | 允许（候选） | 标"候选" |
| 写入正式规则/公式/字段/接口契约 | **禁止**（须证据+审批） | — |
| 标已确认/已批准/已通过 | **禁止**（须人工记录） | — |

## 四、与其它门联动

- 可推断内容 → 标 `【推断】`(INF-xxx)，进附录 D。
- 不可推断内容 → 触发 Evidence Gate（`evidence-gate.md`）→ 骨架/待确认/缺口。
- 涉及审批/权限/规则 → 叠加 Approval Gate（`approval-and-effectiveness.md`）。
- 涉及外部知识 → 叠加 `external-knowledge-policy.md`。

## 五、自检

- [ ] 有没有把"可推断"内容写成肯定结论而未标推断？
- [ ] 有没有把"不可推断"内容（规则/公式/审批人/权限/字段/接口/审批结果/验收/上线）自行补全？
- [ ] AI 建议是否都用了 REC-xxx 并与事实 E/CLM 编号隔离？
