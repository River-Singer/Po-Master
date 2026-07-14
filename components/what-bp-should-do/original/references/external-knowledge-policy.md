# External Knowledge Policy（外部知识策略：默认禁联网补事实）

> 解决"AI 主动搜集自己的数据然后帮你补充"。企业内部 BP 整理任务，**默认禁止使用外部互联网信息补充项目事实**。外部知识只能用于方法论，且必须与项目事实严格隔离。

## 一、默认策略

```yaml
external_knowledge_policy: disabled_by_default
allowed_uses:
  - methodology              # 方法论参考
  - generic_question_generation   # 通用提问维度
  - optional_reference       # 可选参考
forbidden_uses:
  - project_fact_completion  # 补项目事实
  - business_rule_completion # 补业务规则
  - formula_completion       # 补公式
  - field_completion         # 补字段
  - interface_completion     # 补接口字段/契约
  - status_code_completion   # 补状态码
  - migration_mapping_completion  # 补迁移映射
  - approval_inference       # 推断审批
```

## 二、允许：方法论参考（须标记）

外部知识可用于：
- 给行业常见访谈维度；
- 提醒可能存在的风险；
- 提供可选流程优化思路；
- 解释通用概念。

必须标记：
```
【外部参考·非本项目事实】行业中常见做法是将公式配置化。
```

## 三、禁止：填充项目事实

不得用互联网内容补：
- 当前企业的成本公式 / 税率 / 价格口径
- 当前系统字段 / 接口规则
- 企业审批权限 / 业务量
- 当前实施状态
- 本项目是否已通过审批

> 即便用户允许联网，外部内容也只能进"参考建议"（REC-xxx + 【外部参考】标签），**不得自动进入"已确认正文"**。

## 四、隔离规则

| 编号 | 内容 | 能否进正式正文 |
| --- | --- | --- |
| `E-xxx` | 项目原始证据（材料内） | ✅ 可（经 evidence/approval 门） |
| `CLM-xxx` | 项目事实结论 | ✅ 可（经门禁） |
| `APR-xxx` | 人工审批记录 | ✅ 可（引用，证审批状态） |
| `REC-xxx` | AI 建议（含外部参考） | ❌ 仅附录 G，不进事实正文 |
| `INF-xxx` | AI 推断 | ❌ 仅附录 D |

外部知识产生的内容一律走 REC-xxx，与项目事实 E/CLM 严格隔离（见 `traceability.md` 编号分离）。

## 五、与 hard-rules 联动

写入 `hard-rules.md`：不得用外部互联网信息补全项目事实；外部知识仅作方法论参考并标 `【外部参考·非本项目事实】`。

## 六、自检

- [ ] 正文中是否有来自互联网而非材料的项目事实（公式/字段/权限/业务量/税率/审批状态）？
- [ ] 外部参考是否都标了【外部参考】并用 REC-xxx 隔离？
- [ ] 有没有把外部参考直接写进"已确认正文"？
