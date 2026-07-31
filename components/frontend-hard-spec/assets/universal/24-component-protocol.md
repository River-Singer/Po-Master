---
id: master:component-protocol
priority: P1
criticality: standard
injection_mode: always
stages: [prepare, implement, check, release]
triggers: []
must:
  - 新建前搜索现有组件并记录不能复用的原因
  - 高风险组件引入前必须做 POC 验证最困难场景
  - 组件单文件超阈值必须拆分或登记例外
  - 组件归属、Owner、目的和非目标明确
  - Public Component 有类型化 Props、Events、Slots、状态、文档、测试和公开入口
  - 状态至少考虑 loading、empty、error、disabled、readonly、dirty、selected 和 focus
  - 第二个消费者出现时重新评估提升层级
must_not:
  - 为减少几行代码创建无职责组件
  - 传整个 DTO 或万能配置对象
  - 让展示组件偷偷请求接口、改路由或全局状态
  - 从其他页面内部目录引用组件
  - 使用 `确定`、`处理`、`执行` 等模糊按钮文字
scope_hint:
  - 新建/修改页面
  - 新建/修改组件
  - Props/Events/Slots
---
# 24 组件协议

## Scope

P1。定义组件分层、复用门槛、目录、Props、Events、Slots、状态、公共 API 和常见组件行为。

## Non-Scope

不定义页面整体结构、具体框架语法或业务字段语义。

## Terms

- Base Component：无业务语义的基础控件。
- Domain Component：具有稳定领域语义的组件。
- Page-local Component：只服务单页的内部组件。
- Public Component：跨所有者复用并有稳定 contract 的组件。
- Action Button：执行当前上下文主要或次要操作的按钮。

## MUST

- 新建前搜索现有组件并记录不能复用的原因。
- 引入或新建高风险组件（Data Grid、图表、富文本、代码编辑器、文件上传、PDF、日期、树等）前必须做 POC，POC 验证项目最困难场景并通过登记后才能进入生产代码；不得跳过 POC 直接使用。
- 组件必须有规模上限：单文件组件代码行数超过项目规定阈值（无规定时默认 400 行）必须拆分或登记例外；阈值检查由 lint/CI 机器执行。
- 组件归属、Owner、目的和非目标明确。
- Public Component 有类型化 Props、Events、Slots、状态、文档、测试和公开入口。
- 状态至少考虑 loading、empty、error、disabled、readonly、dirty、selected 和 focus。
- 第二个消费者出现时重新评估提升层级。

### 按钮

| 类型 | 用途 |
|---|---|
| Primary | 当前区域唯一主操作 |
| Secondary | 支持操作 |
| Tertiary/Ghost | 低强调操作 |
| Danger | 破坏性操作 |
| Link Button | 页面内轻导航 |
| Icon Button | 图标语义明确的紧凑操作 |

- 同一操作区 MUST 最多一个 Primary。
- 删除 MUST 默认使用 Secondary/Danger 文本按钮，只有确认弹窗最终按钮使用实心危险色。
- 保存中按钮 MUST 显示 Spinner，并禁止重复点击。
- 纯图标按钮 MUST 有 Tooltip 和可访问名称。
- 按钮文字 MUST 使用动宾结构：`保存更改`、`导入数据`、`生成快照`。

点击热区：

| 场景 | 标准 |
|---|---|
| 桌面最小可点击区域 | 32×32px |
| 高频图标按钮 | 建议 32×32px |
| 表格内图标 | 最小视觉尺寸 16px，热区仍为 28–32px |
| 相邻危险操作 | 至少 8px |

Hover/Active/Focus：

- Hover：背景或边框提升一级，不位移。
- Active：背景再加深一级。
- Focus-visible：2px 外环 + 2px 背景间隔。
- Disabled：降低对比但保持文字可读，不响应 Hover。

### 返回按钮（详情页统一）

所有「列表 → 详情」下钻页的返回入口 MUST 统一：

- 位置：返回按钮在详情页 header 最左侧（标题之前）。
- 样式：使用 Secondary 变体、默认尺寸，不得使用小尺寸。
- 图标：左侧箭头。
- 行为：显式导航到对应列表路由，MUST NOT 使用浏览器历史回退。

### 按钮尺寸分层

- 页面 header 操作区 / 工具栏主按钮：默认尺寸。
- 表格行内操作列按钮：小尺寸。
- 同一语境 MUST 统一 size，不得同类页面有的默认有的小。

### Tabs、Menu 与 Context Menu

Tabs 只用于同一对象下的同级视图：

- 桌面端 Tabs SHOULD 最多 5–7 个。
- Tab 状态 SHOULD 写入 URL。
- 切换 MUST 即时生效，不显示“切换成功”Toast。
- 禁用 Tab MUST 说明原因。

Menu：

- 低频操作进入菜单。
- 危险操作 MUST 放在底部并使用分割线。
- 打开后 MUST 默认聚焦第一项。
- 键盘交互 MUST 为：上下键移动、Enter/Space 执行、Esc 关闭。
- 关闭后焦点 MUST 返回触发按钮。

Context Menu：右键菜单只能作为加速方式，不能是唯一入口。

### Modal 与 Drawer

Modal 适用于：破坏性确认、必须阻塞当前流程的短表单、版本回滚确认、保存冲突处理。

- 标题 MUST 说明发生什么。
- 正文 MUST 说明影响对象和不可逆后果。
- 主按钮 MUST 明确动作。
- Cancel 在左，确认在右。
- 删除确认按钮 MUST 使用 Danger。
- 不要求用户输入额外确认字符串，除非是重大批量不可逆操作。

Drawer/Side Sheet 适用于：查看详情、筛选、审批记录、版本历史、不阻断主任务的辅助信息。

### Hover、Click 与 Motion

Click：

- 单击行为 MUST 一致：表格单击选中、双击编辑；链接单击导航；按钮单击执行操作。
- 长操作提交后 MUST 立即反馈处理中。
- MUST 防止重复点击造成重复提交。

Motion：

- 普通过渡：120–160ms。
- Modal/Drawer：180–240ms。
- 只使用 opacity、transform。
- MUST 支持 `prefers-reduced-motion`。

Hover：

- 可用 Hover 显示 Tooltip、行高亮和低频快捷操作，强化可点击性。
- MUST NOT 用 Hover 展示关键业务信息、作为删除或保存入口的唯一显示方式、改变布局尺寸或做大幅位移缩放。

## MUST NOT

- MUST NOT 为减少几行代码创建无职责组件。
- MUST NOT 传整个 DTO 或万能配置对象。
- MUST NOT 让展示组件偷偷请求接口、改路由或全局状态。
- MUST NOT 从其他页面内部目录引用组件。
- MUST NOT 使用 `确定`、`处理`、`执行` 等模糊按钮文字。
- MUST NOT 用按钮模拟导航跳转。
- MUST NOT 使用缩放动画作为按钮按下效果。
- MUST NOT 用 Tabs 承担整个系统一级导航。
- MUST NOT 让右键菜单成为操作的唯一入口。
- MUST NOT 使用 Drawer 承载破坏性确认。
- MUST NOT 在同一元素中混用单击选中和单击导航。
- MUST NOT 对表格行做弹性动画。

## SHOULD

- SHOULD 使用受控输入和语义事件。
- SHOULD 提供可运行示例和弃用策略。
- SHOULD 将高频图标按钮热区设为 32×32px。
- SHOULD 用 Hover 显示 Tooltip、行高亮和低频快捷操作，强化可点击性。

## Contract

```text
Purpose, Owner, Props, Events, Slots, PublicMethods,
States, Permissions, Accessibility, Tokens, ReuseRules, ForbiddenChanges
```

## Checklist

- [ ] 复用搜索完成。
- [ ] 分层和公开入口正确。
- [ ] 接口与状态完整。
- [ ] 测试、示例和 a11y 齐全。
- [ ] 按钮类型、热区、命名、Focus-visible 已复核。
- [ ] Tabs、Menu 键盘交互、右键菜单非唯一入口已复核。
- [ ] Modal/Drawer 使用场景与确认文案已复核。
- [ ] Hover 禁区、单击行为一致性、Motion 时长与 `prefers-reduced-motion` 已复核。

## Examples

### 内容示例，可删除

业务状态标签放领域层，基础 Tag 只负责通用视觉和语义。

返回按钮位于详情页 header 最左侧，使用 Secondary 变体和默认尺寸，显式导航回列表。

## Anti-patterns

创建 `CommonTable2`，接收任意对象并在内部请求多个业务 API。

把删除入口只藏在右键菜单或 Hover 才显示的按钮里；用 `blueButton`、`bigCard` 命名组件；确认弹窗主按钮写“确定”而不写明动作与影响范围。

## Ownership

组件 Owner 维护 contract，调用方遵守公开 API，Design System Owner 维护基础组件视觉。

## Change Policy

公共 API 变化遵循影响评估、兼容、deprecated、迁移和删除周期。
