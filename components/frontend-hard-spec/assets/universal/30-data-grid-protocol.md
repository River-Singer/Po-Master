---
id: master:data-grid-protocol
priority: P1
criticality: standard
injection_mode: always
stages: [prepare, implement, check, release]
triggers: []
must:
  - 表格通过统一壳和 typed Column Schema 渲染
  - 每列有稳定 key、标题、值类型、宽度策略、权限和导出规则
  - 大数据使用服务端分页/筛选/排序及虚拟化
  - 列配置按页面、表格、用户和 schema 版本隔离
  - 列宽修复先判断单页、同类型、领域 preset、表格壳或全局 token
must_not:
  - template 手写列或跨页面复制列数组
  - 为单页列宽修改全局 CSS
  - 改表格壳后只验证当前页面
  - 前端加载全量数据假分页
  - 不同类型表格共享污染配置 key
scope_hint:
  - 宽表
  - 数据表格
  - 列宽/虚拟化/导出
---
# 30 数据表格协议

## Scope

P1。定义表格壳、列 schema、列宽、固定列、分页、排序筛选、虚拟滚动、行内编辑、保存视图和导出。

## Non-Scope

不定义业务字段口径，不允许表格库决定页面权限和数据契约。

## Terms

- Grid Type：可编辑宽表、只读表、报表、主数据表等类型。
- Column Schema：列 key、标题、值类型、宽度、对齐、权限、编辑和导出契约。
- Saved View：用户保存的列、筛选、排序和分页配置。
- Row-level Dirty Model：可编辑表格以行为单位保存未提交 draft，显式保存后才提交。

## MUST

- 表格通过统一壳和 typed Column Schema 渲染。
- 每列有稳定 key、标题、值类型、宽度策略、权限和导出规则。
- 大数据使用服务端分页/筛选/排序及虚拟化。
- 列配置按页面、表格、用户和 schema 版本隔离。
- 列宽修复先判断单页、同类型、领域 preset、表格壳或全局 token。
- 公共壳变更验证全部 Grid Type。
- 可编辑宽表 MUST 采用行级 dirty 模型：编辑入口为双击或 Enter；dirtyRows 按 rowKey 保存 draft；整行保存、全部保存或 Ctrl+S 才提交。
- MUST NOT 在 `blur` 时静默提交关键数据。单元格失焦仅更新本地 draft，不直接写回权威行值。
- 存在未保存编辑时 MUST 显示未保存提示，并在离开路由前确认。
- 可编辑宽表每行最右端 MUST 提供独立操作按钮（保存/删除）。保存只提交该行 draft；删除 MUST 二次确认。
- 操作列 MUST 冻结在右侧。
- Tab/Shift+Tab MUST 在可编辑列之间跨行移动；Enter 进入编辑；单击不得直接编辑高风险表格。
- 标识列链接 MUST 阻止冒泡到行选择/点击事件；标识列本身不得同时承担整行选择触发器。
- 冻结列 / 冻结表头 MUST 使用表格层级 token，不得手写魔法 z-index。
- 表格正文字号 MUST 统一使用表格字号 token。
- 颜色/链接类 MUST 放在单元格内的 span 上，不得直接放在单元格上，避免被表格单元格样式覆盖。

## MUST NOT

- MUST NOT template 手写列或跨页面复制列数组。
- MUST NOT 为单页列宽修改全局 CSS。
- MUST NOT 改表格壳后只验证当前页面。
- MUST NOT 前端加载全量数据假分页。
- MUST NOT 不同类型表格共享污染配置 key。
- MUST NOT 单击即进入编辑、`blur` 自动提交或静默粘贴写入。
- MUST NOT 让保存视图只保存列配置却丢失筛选、排序、权限版本或 schemaVersion。
- MUST NOT 让汇总行参与编辑、选择、批量赋值、dirtyRows 或提交。
- MUST NOT 让行内关键操作只在 Hover 时才出现，或多选行只依赖背景色表达选中。
- MUST NOT 只用浅黄色背景表达 Unsaved 单元格/行。
- MUST NOT 把颜色/链接类直接放在单元格上。
- MUST NOT 把多列宽表强制压缩到屏幕宽度，或在窄屏把表格转为卡片。
- MUST NOT 仅导出当前 DOM，或使用数组索引作为业务 Row ID。
- MUST NOT 把列配置责任全部交给用户而不提供默认业务视图。

## SHOULD

- SHOULD 固定关键标识/操作列并限制冻结总宽。
- SHOULD 支持键盘、复制粘贴、冲突和保存视图的明确契约。
- SHOULD 将选择、记录编号、关键名称作为默认冻结关键列。

## Contract

```text
GridType, RowKey, ColumnSchema[], ServerOperations,
Virtualization, SavedViewKey, ExportScope, Permissions,
DirtyRowModel, ValidationPolicy
```

## Checklist

- [ ] 表格由 schema 驱动。
- [ ] 列宽影响层级正确。
- [ ] 大数据和配置隔离安全。
- [ ] 导出与当前视图一致。
- [ ] 行级 dirty、未保存提示、离开拦截、Tab 跳格已验证。
- [ ] 标识列链接阻止冒泡，不切换行选中。
- [ ] 冻结列使用表格层级 token。
- [ ] 表格字号统一。
- [ ] 颜色/链接类放在单元格内的 span 上。

## Examples

### 内容示例，可删除

同类型报表共享 column preset；单页例外写在 page contract，不改可编辑宽表。

可编辑宽表的 Unsaved 单元格使用明确标记而非浅黄色背景，因为 Formula 单元格的琥珀背景已占用黄色语义。

颜色/链接类放在 td 内的 span 上：

```html
<!-- Wrong: 链接类在 td 上，被表格单元格样式覆盖 -> 灰色 -->
<td class="identifier-link" @click="goDetail(row)">{{ row.id }}</td>

<!-- Correct: 链接类在 span 上，颜色生效 -->
<td><span class="identifier-link" @click.stop="goDetail(row)">{{ row.id }}</span></td>
```

## Anti-patterns

为某报表加全局 `.table td { width }`，导致所有列表和宽表一起变化。

把 33 列宽表强制压缩进屏幕宽度，或在窄屏把表格转成卡片，破坏数据对比能力。

可编辑表格在 blur 时静默提交，导致半成品行入库和请求风暴。

## Ownership

表格平台 Owner 维护壳，领域 Owner 维护列 schema，页面 Owner 维护例外。

## Change Policy

列 schema 和保存视图结构必须版本化；公共行为变化遵循影响评估和视觉回归。
