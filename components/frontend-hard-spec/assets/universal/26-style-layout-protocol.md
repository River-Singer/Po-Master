---
id: master:style-layout-protocol
priority: P1
criticality: standard
injection_mode: always
stages: [prepare, implement, check, release]
triggers: []
must:
  - 明确全局、组件、主题和第三方样式边界
  - 外层负责布局与 overflow，内层不得反向撑爆
  - 固定格式控件定义稳定尺寸、min/max 或比例
  - 文本换行、截断、tooltip 和横向滚动有统一规则
  - z-index 只能来自层级 token
must_not:
  - 为单页问题修改全局 CSS
  - 依赖特定父 DOM 才能正常显示
  - 使用孤立 magic number、无来源 z-index 和随意 `!important`
  - 通过缩小字体掩盖溢出
  - 在业务页面硬编码父容器宽度
scope_hint:
  - 新建/修改页面
  - 新建/修改组件
  - CSS 尺寸/溢出/响应式
---
# 26 样式与布局协议

## Scope

P1。定义 CSS 组织、尺寸职责、溢出、层级、响应式、第三方覆盖、布局稳定和令牌引用规则。

## Non-Scope

不定义品牌色值、页面业务结构或组件 API。

## Terms

- Layout Owner：负责外层尺寸和区域关系的容器。
- Content Owner：负责内部内容排布的组件。
- Stable Dimension：动态状态下不引发布局跳动的尺寸约束。
- Ghost Token：在当前唯一加载令牌源中未定义、仅存在于旧源或其他文件中的变量名。

## MUST

- 明确全局、组件、主题和第三方样式边界。
- 外层负责布局与 overflow，内层不得反向撑爆。
- 固定格式控件定义稳定尺寸、min/max 或比例。
- 文本换行、截断、tooltip 和横向滚动有统一规则。
- z-index 只能来自层级 token。
- 响应式断点和密度切换有验收矩阵。
- 引用任何 CSS 变量前 MUST 确认它在当前唯一加载令牌源中被定义；MUST NOT 引用 Ghost Token。
- 表格正文字号 MUST 统一使用表格字号 token，不得在手写表格使用更小字号造成视觉不一致。
- 搜索框、模态框等重复尺寸 MUST 使用语义令牌，不得各页面硬编码。

### 滚动策略

一个视觉方向只允许一个主要滚动容器：

- **报表内部滚动**：适用于纯报表列表页、数据量大的主数据页。页面根节点 `height: 100%` + flex 链；表格容器 `flex: 1; min-height: 0; overflow: auto`；表格使用 `height="100%"`。
- **内容全部展开 + 页面整体滚动**：适用于数据量不大的详情展开项、小数据明细模块。页面根节点不设置 `height: 100%`；表格不设置高度，按内容自然撑高；由应用级页面容器提供页面级纵向滚动。

不得在同一直播方向同时使用页面纵向滚动和表格内部纵向滚动而没有明确的 owner 和验证证据。

### 层级

z-index 只能使用设计系统定义的层级 token，至少区分 sticky、dropdown、drawer、modal、notification、global-blocker。不得通过不断增大数字修复遮挡。

表格冻结列 / 冻结表头 MUST 使用对应表格层级 token；模态框与遮罩 MUST 使用对应模态层级 token。MUST NOT 手写 `z-index: 1 / 2 / 50 / 999` 等魔法数字。

## MUST NOT

- MUST NOT 为单页问题修改全局 CSS。
- MUST NOT 依赖特定父 DOM 才能正常显示。
- MUST NOT 使用孤立 magic number、无来源 z-index 和随意 `!important`。
- MUST NOT 通过缩小字体掩盖溢出。
- MUST NOT 在业务页面硬编码父容器宽度。
- MUST NOT 使用无来源魔法间距、颜色、阴影和 z-index。
- MUST NOT 同时出现页面纵向滚动和表格内部纵向滚动而没有明确的 owner 和验证证据。

## SHOULD

- SHOULD 优先使用标准 layout primitives。
- SHOULD 集中第三方样式适配。
- SHOULD 把重复出现的人工判断沉淀为 Contract 或 Checklist。

## Contract

```text
Container, SizeOwner, OverflowPolicy, MinMax,
BreakpointBehavior, ZIndexToken, TextPolicy,
TokenSource, GhostTokenMapping
```

## Checklist

- [ ] 尺寸责任明确。
- [ ] 长文本和小屏不破坏布局。
- [ ] 层级和第三方覆盖集中。
- [ ] 动态状态无跳动。
- [ ] 所有引用的 CSS 变量均存在于当前加载的令牌源；无 Ghost Token。
- [ ] 表格字号统一，未在手写表格使用更小字号。
- [ ] 搜索框、模态框等重复尺寸使用语义令牌。

## Examples

### 内容示例，可删除

页面容器管理横向滚动，表格声明最小内容宽度，单元格不硬编码页面宽度。

报表内部滚动：页面根 `height: 100%` → flex 链 → 表格容器 `flex: 1; min-height: 0; overflow: auto` → 表格 `height="100%"`。

内容展开：页面根不设置 `height: 100%`，表格不设置高度，由应用页面容器提供纵向滚动。

## Anti-patterns

为修复一个弹窗把全局 z-index 提到极大值，随后所有 dropdown 层级失控。

在手写表格正文使用更小字号，导致与统一表格壳字号不一致。

## Ownership

Design System Owner 维护 token，Layout Owner 维护区域，组件 Owner 维护内部样式。

## Change Policy

全局布局和层级变化必须评估全部页面类型并执行视觉回归。
