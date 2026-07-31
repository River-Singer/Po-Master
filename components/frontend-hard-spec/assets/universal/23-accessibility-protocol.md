---
id: master:accessibility-protocol
priority: P1
criticality: standard
injection_mode: always
stages: [prepare, implement, check, release]
triggers: []
must:
  - 默认目标必须达到 WCAG 2.2 AA
  - 所有交互键盘可达，焦点顺序与视觉顺序一致
  - 使用原生语义或完整等价语义
  - 弹层打开后接管焦点，关闭后返回触发点
  - 错误与字段关联，动态状态可被读屏识别
must_not:
  - 用无语义 div 模拟按钮
  - 移除焦点轮廓而无替代
  - 只靠颜色、hover 或 tooltip 传递关键信息
  - 弹层焦点泄漏到背景
  - 仅以自动化扫描通过作为可访问性验收证据
scope_hint:
  - 新建/修改页面
  - 新建/修改组件
  - 键盘/焦点/读屏
  - 宽表可访问性
---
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

- 默认目标必须达到 WCAG 2.2 AA；未满足项必须记录适用成功准则、影响、替代路径、Owner 和修复期限。
- 所有交互键盘可达，焦点顺序与视觉顺序一致。
- 使用原生语义或完整等价语义。
- 弹层打开后接管焦点，关闭后返回触发点。
- 错误与字段关联，动态状态可被读屏识别。
- 颜色不是唯一信息来源，文本和交互满足项目对比度标准。
- 缩放和 reduced-motion 场景可用。
- 键盘焦点不得被吸顶栏、浮层或其他作者创建内容完全遮挡。
- 依赖拖拽的操作必须提供无需拖拽的等价路径；交互目标尺寸与间距必须满足适用的 WCAG 2.2 AA 成功准则。
- 状态消息、异步结果和进度变化必须在不抢夺焦点的前提下可被辅助技术识别。
- 登录与认证流程必须兼容密码管理器和粘贴，不得要求用户仅靠记忆、转录或解谜完成认证；安全例外需走批准流程。
- 同一流程已输入的信息不得无理由要求重复录入；高风险操作必须提供确认、复核、撤销或等效防错机制。

## MUST NOT

- MUST NOT 用无语义 div 模拟按钮。
- MUST NOT 移除焦点轮廓而无替代。
- MUST NOT 只靠颜色、hover 或 tooltip 传递关键信息。
- MUST NOT 弹层焦点泄漏到背景。
- MUST NOT 仅以自动化扫描通过作为可访问性验收证据。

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
- [ ] 焦点无遮挡，拖拽有替代，目标尺寸合规。
- [ ] 认证、重复录入与高风险操作完成专项检查。

## Examples

### 内容示例，可删除

对话框打开聚焦标题或首个字段，关闭后返回原按钮，并宣布提交结果。

## Anti-patterns

可点击 div 只支持鼠标，状态只用红绿颜色区分。

## Ownership

组件 Owner 负责实现，设计 Owner 负责视觉，QA/Accessibility Owner 负责验收。

## Change Policy

可访问性例外必须记录阻塞原因、替代路径、Owner 和修复期限。
