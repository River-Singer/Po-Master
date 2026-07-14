# Readiness Gate（研发就绪门禁 + Golden Sample）

> 解决"章节写满就自动通过"。每个功能模块有独立的**就绪度**，与全局 maturity 分层（maturity=全局/claim 级，readiness=每功能级）。任一关键项缺失 → `development_readiness: blocked`，AI 不得改成通过。

## 一、功能就绪级别

| 级别 | 含义 |
| --- | --- |
| **Concept** | 只有概念和目标 |
| **Discovered** | 已识别用户、场景、问题 |
| **Defined** | 主要流程和需求已定义 |
| **Designed** | 规则、状态、数据、异常已设计 |
| **Dev Ready** | 具备开发条件 |
| **Accepted** | 已完成验收 |

> 链路：需求完整 ≠ 规则完整 ≠ 设计通过 ≠ 研发就绪 ≠ 验收通过。每一级独立判定。

## 二、进入 Dev Ready 的必填项（以"成本分析"为例）

- ✅ 分析对象明确 / 适用范围明确
- ✅ 输入数据明确 / 数据来源明确
- ✅ 计算公式明确 / 公式版本明确 / 生效时间明确
- ✅ 分摊规则明确 / 税务和币种口径明确 / 精度和舍入规则明确
- ✅ 缺失值和异常值处理明确
- ✅ 权限明确 / 输出形式明确
- ✅ 示例数据通过人工验算
- ✅ 业务负责人确认（APR-xxx）
- ✅ 验收样例明确

上方所列均为**关键项**，任一缺失 → `development_readiness: blocked`，AI 不得自动改通过。

## 三、阻断的正确输出

```
【阻断-P0】成本计算规则缺：分摊方式/税务口径/舍入规则/生效日期（均无证据）。
该功能当前就绪度 = Defined，不可进入 Dev Ready。
当前允许产出：功能目标 / 输入项候选 / 输出展示需求 / 待确认问题 / 公式配置能力建议。
当前禁止产出：正式计算公式 / 字段映射 / 验收数值 / "研发就绪"结论。
```

> 这比生成一份假完整的设计文档更专业。

## 四、Golden Sample（公式/复杂规则的强校验）

文字公式仍可能理解错。要求业务提供 `输入→预期中间结果→预期最终结果`，至少：

| 类型 | 用途 |
| --- | --- |
| 正常样例 | 主路径 |
| 边界样例 | 极值/临界 |
| 异常样例 | 缺失/脏数据 |
| 特殊业务样例 | 特例分支 |
| 历史真实样例 | 真实口径 |

AI 可验算：`公式 + 输入数据 → 是否得到业务认可的预期结果`。但 **AI 不能自行宣布通过**：

```yaml
validation:
  sample_count: 5
  machine_calculation_passed: true
  business_confirmation: false
  final_status: pending_business_confirmation
```

## 五、与其它门联动

- Readiness 依赖 Evidence Gate（公式须有证据）+ Approval Gate（须 APR 确认）+ Inference Gate（不得自造）。
- 就绪度结果写入附录"整体完整度打分表"（见 `gap-checklist.md` 第八节）。
- 阶段裁定：D4 研发就绪要求所有相关功能 ≥ Dev Ready；否则只能停在 D3。

## 六、自检

- [ ] 每个功能模块是否都标了 readiness 级别？
- [ ] blocked 的功能有没有被 AI 偷偷标成 ready/通过？
- [ ] 公式/复杂规则是否有 Golden Sample 且 final_status 未经业务确认？
