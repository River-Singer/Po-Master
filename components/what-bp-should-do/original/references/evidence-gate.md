# Evidence Gate（证据门禁：有没有资格下这个结论）

> Background 解决"AI 知不知道在处理什么项目"；**Evidence Gate 解决"AI 有没有资格写出这条结论"**。不同内容类型需要不同证据等级；高风险对象无证据时不得生成正式内容。

## 一、内容类型 → 最低证据要求 → 无证据时允许输出

| 内容类型 | 最低证据要求 | 无证据时允许输出 |
| --- | --- | --- |
| 项目背景 | 访谈或材料描述 | 可标"初步判断" |
| 用户痛点 | 至少一个明确来源 | 可记为单方陈述 |
| 功能需求 | 明确访谈/纪要/文件 | 可生成需求草案 |
| **业务规则** | 业务负责人/制度/已确认文档 | **只能列待确认规则** |
| **计算公式** | 正式规则/样例反推并经确认 | **不得生成正式公式** |
| 数据字段 | 数据样本/字典/接口/页面 | 不得自行补字段 |
| 接口契约 | 接口文档/系统负责人确认 | 只能提出接口需求 |
| 权限规则 | 负责人确认/制度/现有权限表 | 不得按常识分配权限 |
| **审批结论** | 明确审批记录 | **不得推断已通过** |
| 验收结果 | 测试证据 + 签字 | 不得自动标记通过 |

> 关键边界：**"需要成本分析功能"只能证明功能需求存在，不能证明任何具体公式成立。**

> §二 所有高风险对象（财务口径/税务/价格成本/合规/数据删除/接口字段与状态码/迁移映射等）**统一适用**：最低证据=业务负责人确认/制度/签字记录；无证据=只列需求/候选/待确认骨架（详见 §四 公式示例）。本表未单列的高风险类型按此统一规则处理。

## 二、高风险对象清单（严格门禁，不得仅凭 AI 推断）

计算公式 / 财务口径 / 税务规则 / 价格与成本规则 / 权限与审批规则 / 合规规则 / 数据删除规则 / 接口字段与状态码 / 迁移映射 / 验收结论。

## 三、generation_permission（对象级生成权限）

高风险规则对象应带生成权限，例如：

```yaml
rule_id: RULE-COST-001
name: 总成本计算公式
risk_level: critical
evidence_requirements:
  minimum_authority: business_owner      # A 级
  minimum_sources: 1
  accepted_source_types:
    - signed_rule_document
    - approved_meeting_minutes
    - business_owner_confirmation
    - validated_calculation_sample
status: incomplete                        # 证据不足
known_inputs: [material_cost, logistics_cost]
unknown_items:
  - labor_cost_inclusion
  - tax_basis
  - allocation_method
  - rounding_rule
  - effective_date
generation_permission:
  formal_formula: false                   # 不得生成正式公式
  illustrative_formula: false
  formula_skeleton: true                  # 允许公式骨架
  question_list: true                     # 允许列待确认问题
```

## 四、成本公式示例（正确输出 = 骨架 + 缺口，不是编公式）

材料只有"系统需要提供成本分析功能，计算材料、人工、运输等成本"。AI 最多输出：

```
【信息缺失-P0】成本计算公式尚未确认，本功能不具备研发实现条件。
已知构成项：材料成本、运输成本
待确认：是否含人工成本 / 是否含税费 / 分摊依据 / 汇率取值 / 舍入规则 / 生效日期
→ 在上述确认前，不生成具体计算公式（formal_formula=false）。
```

不得输出 `总成本 = 材料成本 + 人工成本 + 运输成本 + 管理费用` 这类"看起来合理但可能完全错误"的正式公式——真实企业可能是 `标准成本 = 采购净价 + 包装费 + 运输分摊 + 关税 − 返利摊销 + 特殊附加费`，且不同工厂/供应商/生效时间用不同公式。

## 五、与 status-model / approval 联动

- 证据不足 → 高风险对象只要 `evidence_status ≠ confirmed`（即 unsupported/reported/documented/**corroborated**/inferred/conflicting；多源一致仍不够）→ 触发 Evidence Gate → 降级为骨架/待确认。
- 证据充分但未经审批 → 见 `approval-and-effectiveness.md`（confirmed ≠ approved）。
- 证据充分 + 已审批 + 已生效 → 才可写正式结论并标 `【已确认】`。

## 六、Golden Sample（对公式/复杂规则的强证据）

公式/复杂规则仅有文字仍可能理解错。要求业务提供：输入→预期中间结果→预期最终结果（至少正常/边界/异常/特殊/历史各 1）。AI 可验算 `公式+输入→预期`，但 `final_status` 须业务确认（见 `dev-readiness.md`）。

## 七、输出目标重定义（允许"阻断"）

完整 ≠ 填满所有章节。**完整 = 所有已知、未知、冲突、阻断都被准确表达。** 证据不足时正确输出是"标阻断 + 列缺口"，而非编一份假完整设计。
