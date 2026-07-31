# 38 国际化协议

## Scope

P2。定义文案 key、语言、日期时间、数字、金额、币种、单位和枚举本地化。

## Non-Scope

不翻译用户数据，不定义金额精度和业务时区本身。

## Terms

- Locale：语言和地区格式组合。
- Translation Key：稳定文案标识。
- Formatting Policy：日期、数字、金额和单位的统一规则。

## MUST

- 明确支持 locale、默认值和回退。
- 业务文案使用稳定 key，不用翻译文本做逻辑判断。
- 日期、时间、数字、金额、百分比、币种、单位和枚举统一格式化。
- 空值、缺省值的显示文案必须纳入 formatter registry，禁止各页面自行硬编码。
- formatter registry 是日期、时间、数字、金额、百分比、币种、单位、枚举和空值显示的唯一来源。
- 枚举有翻译 key、未知值和废弃值策略。
- 布局适应最长目标语言和文本方向。

## MUST NOT

- MUST NOT 各页面自行格式化数据。
- MUST NOT 用中文/英文标题作为程序 key。
- MUST NOT 复制组件实现多语言。
- MUST NOT 将格式化字符串用于计算或排序。

## SHOULD

- SHOULD 支持缺失 key 检测和伪本地化。
- SHOULD 明确存储时区与显示时区。

## Contract

```text
Locale, Fallback, KeyNamespace, DateTimePolicy,
NumberPolicy, CurrencyPolicy, UnitPolicy, EnumPolicy, EmptyPolicy
```

### Formatter Registry

`outputs/frontend/10_planned/formatter-registry.yaml` 记录项目级 formatter 策略：

```text
Category, PolicyId, DefaultValue, UnknownValue, DeprecatedValue,
Examples, Owner, Version
```

- Category 至少覆盖 date、time、datetime、number、money、percent、currency、unit、enum、empty。
- 每个页面或组件必须通过 registry 中声明的 formatter 输出值，禁止本地拼接格式。

## Checklist

- [ ] locale 与回退明确。
- [ ] 文案来源统一。
- [ ] 格式化和枚举统一。
- [ ] 空值/缺省值显示在 formatter registry 中定义。
- [ ] 长文案布局通过。
- [ ] formatter-registry.yaml 已维护。

## Examples

### 内容示例，可删除

百分比保留原始数值，统一 formatter 按 locale 显示，排序使用原始值。

## Anti-patterns

模板拼接币种和单位，切换语言后顺序、间距和小数规则错误。

## Ownership

产品/内容 Owner 维护语言范围，i18n Owner 维护工具和 key，领域 Owner 维护枚举语义。

## Change Policy

Key 改名先提供别名或迁移；新增 locale 必须补资源、格式和布局回归。
