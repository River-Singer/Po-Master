---
id: master:monetary-precision-protocol
priority: P1
criticality: standard
injection_mode: always
stages: [prepare, implement, check, release]
triggers: []
must:
  - 金额声明 amount、currency、scale 和舍入规则
  - 传输使用十进制字符串或无歧义最小单位整数
  - 权威计算使用 Decimal/BigDecimal 等十进制能力
  - 区分原始、计算、展示和导出值
  - 汇总按正式顺序计算和舍入
must_not:
  - 使用二进制浮点执行正式金额累计、乘除和相等比较
  - 用 `toFixed` 代替十进制计算
  - 混合币种直接求和
  - 页面、报表、导出各自决定精度
  - 用格式化字符串参与排序、筛选、比较或提交
scope_hint:
  - 金额
  - 比例
  - 报表
  - 汇总舍入
  - 币种
---
# 13 金额精度协议

## Scope

P1。定义金额、单价、成本、汇率、比例和汇总的传输、计算、比较、展示与导出精度。

## Non-Scope

不定义业务公式、税务政策、币种范围或最终结算口径。

## Terms

- Amount：十进制定点值。
- Currency：正式币种标识。
- Scale：小数位数量。
- Rounding Mode/Stage：舍入方式与时点。
- Preview Calculation：前端为交互反馈提供的临时金额预览，不是正式结果。

## MUST

- 金额声明 amount、currency、scale 和舍入规则。
- 传输使用十进制字符串或无歧义最小单位整数。
- 权威计算使用 Decimal/BigDecimal 等十进制能力。
- 区分原始、计算、展示和导出值。
- 汇总按正式顺序计算和舍入。
- 百分比声明传输倍率。
- 项目 MUST 提供唯一共享 Money/Decimal adapter 和 formatter；页面/组件 MUST 复用，禁止各自实现 `formatMoney`、`toFixed` 或千分位逻辑。
- 金额输入、展示、排序、筛选、导出和复制粘贴必须经同一 Money adapter。
- 表格列 schema 中的金额列必须声明 raw value、display value、sort value、filter value、export value、currency、unit 和 rounding stage。
- 前端 Preview Calculation（如 KPI 汇总、行内 recompute）MUST 标注 `TODO(backend-ready)`，不得冒充正式保存值。
- 金额和数量在表格与表单中右对齐。
- 负数使用负号展示，不用括号替代。
- 千分位只由展示层处理，不进入传输值、计算值或存储值。
- 币种存在时显式显示币种代码，不只显示货币符号。

## MUST NOT

- MUST NOT 使用二进制浮点执行正式金额累计、乘除和相等比较。
- MUST NOT 用 `toFixed` 代替十进制计算。
- MUST NOT 混合币种直接求和。
- MUST NOT 页面、报表、导出各自决定精度。
- MUST NOT 用格式化字符串参与排序、筛选、比较或提交。
- MUST NOT 在 `ColumnDef.formula`、表格 cell renderer、图表 option、导出 mapper 或 Worker 中临时使用 `Number()`、`parseFloat()`、`toFixed()` 处理金额。
- MUST NOT 用括号替代负号表示负数。
- MUST NOT 用红色表示所有负数；只有业务意义为风险时才使用红色。

## SHOULD

- SHOULD 使用统一 Money/Decimal 类型、parser 和 formatter。
- SHOULD 测试负数、极值、尾数 5、汇总和跨币种边界。
- SHOULD 在金额列头或口径帮助中显示币种、单位和精度。

## Contract

```text
Money { amount: decimal-string, currency: string, scale: integer }
Rule { calculationScale, displayScale, roundingMode, roundingStage }
Column { rawType, displayScale, sortValue, filterValue, exportValue, currency, unit, previewOnly }
Display { amountAlign, quantityAlign, negativeFormat, thousandsSeparator, currencyDisplay, negativeColor }
```

## Checklist

- [ ] amount/currency/scale/rounding 完整。
- [ ] 未使用浮点做正式计算。
- [ ] 展示、汇总和导出一致。
- [ ] 比例和跨币种语义明确。
- [ ] 使用统一 Money adapter，无页面私有格式化。
- [ ] Preview Calculation 标注 `TODO(backend-ready)`，不冒充正式结果。
- [ ] 金额与数量右对齐，负数使用负号，未对所有负数滥用红色。
- [ ] 千分位仅存在于展示层。

## Examples

### 内容示例，可删除

保留接口金额字符串，通过统一 formatter 展示，不先转为浮点数。

## Anti-patterns

用 `parseFloat` 累加成本，再 `toFixed(2)` 生成正式报表。

所有负数统一标红并用括号展示，使无风险语义的负数被误读为业务风险。

## Ownership

业务/财务定义口径，后端负责权威计算，前端负责无损传输，QA 验证边界。

## Change Policy

精度、币种、舍入或比例语义变化属于破坏性契约变更，必须同步全链路。
