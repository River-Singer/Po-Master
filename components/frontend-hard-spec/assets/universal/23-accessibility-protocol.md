# 23 可访问性协议

## Scope

P1。定义键盘、焦点、语义、读屏、对比度、缩放和 reduced-motion 要求。

## Non-Scope

不替代具体组件业务规则，不以自动化扫描代替人工验证。

## Terms

- Accessible Name：辅助技术识别控件的名称。
- Focus Management：打开、关闭和导航时的焦点控制。
- Live Region：读屏宣布动态状态的区域。

## MUST

- 所有交互键盘可达，焦点顺序与视觉顺序一致。
- 使用原生语义或完整等价语义。
- 弹层打开后接管焦点，关闭后返回触发点。
- 错误与字段关联，动态状态可被读屏识别。
- 颜色不是唯一信息来源，文本和交互满足项目对比度标准。
- 缩放和 reduced-motion 场景可用。

## MUST NOT

- MUST NOT 用无语义 div 模拟按钮。
- MUST NOT 移除焦点轮廓而无替代。
- MUST NOT 只靠颜色、hover 或 tooltip 传递关键信息。
- MUST NOT 弹层焦点泄漏到背景。

## SHOULD

- SHOULD 以 WCAG 2.2 AA 为默认目标。
- SHOULD 自动扫描加人工键盘/读屏抽查。

## Contract

```text
Component, Role, AccessibleName, KeyboardMap,
FocusEntry, FocusReturn, LiveAnnouncements, ContrastRequirement
```

## Checklist

- [ ] 键盘路径完整。
- [ ] 焦点可见且可恢复。
- [ ] 语义和读屏标签正确。
- [ ] 对比度、缩放和动效通过。

## Examples

### 内容示例，可删除

对话框打开聚焦标题或首个字段，关闭后返回原按钮，并宣布提交结果。

## Anti-patterns

可点击 div 只支持鼠标，状态只用红绿颜色区分。

## Ownership

组件 Owner 负责实现，设计 Owner 负责视觉，QA/Accessibility Owner 负责验收。

## Change Policy

可访问性例外必须记录阻塞原因、替代路径、Owner 和修复期限。
