---
id: master:routing-url-protocol
priority: P1
criticality: standard
injection_mode: always
stages: [prepare, implement, check, release]
triggers: []
must:
  - 每个页面路由有稳定 name、path、page key、title、权限和布局 meta
  - 分页、筛选、排序、tab 等 Shareable State 进入 URL
  - Query 有 schema、默认值、解析失败兜底和版本策略
  - 返回恢复分页、筛选、排序和必要视图状态
  - 401、403、404、500 和资源删除有统一路由策略
must_not:
  - 把 token、敏感信息、大对象和未提交表单放入 URL
  - 用标题字符串或 URL 截取判断菜单
  - 在页面直接修改全局路由表
  - 改 path/name 而不更新调用方
  - 用页内 view 切换 / 条件渲染代替列表-详情路由
scope_hint:
  - 新建/修改页面
  - 路由
  - URL 状态
  - 返回恢复
---
# 29 路由与 URL 协议

## Scope

P1。定义路由命名、参数、URL 状态、返回恢复、守卫和异常页面。

## Non-Scope

不定义页面内部布局、权限来源和全局状态库。

## Terms

- Route Contract：name、path、meta 和页面 key 的稳定定义。
- Shareable State：刷新、分享、返回后应恢复的状态。
- Ephemeral State：弹窗、hover、未提交输入等临时状态。
- Route Meta：路由上的页面、权限和布局元数据。

## MUST

- 每个页面路由有稳定 name、path、page key、title、权限和布局 meta。
- 分页、筛选、排序、tab 等 Shareable State 进入 URL。
- Query 有 schema、默认值、解析失败兜底和版本策略。
- 返回恢复分页、筛选、排序和必要视图状态。
- 401、403、404、500 和资源删除有统一路由策略。
- 所有 route `name` MUST 来自项目路由命名常量，禁止硬编码字符串。
- 详情页返回按钮 MUST 显式导航到对应列表路由，MUST NOT 使用浏览器历史回退。
- 列表页与详情页 MUST 共享同一数据源 composable，保证深链接和返回一致性。
- L3/L4 tab 状态 MUST 接入 URL query，不得只保存在组件本地变量。

### 路由 Meta

```ts
type RouteMeta = {
  title: string;
  pageKey: string;
  permissionCodes: string[];
  layoutType: string;
  requiresAuth: boolean;
  keepAlive: boolean;
};
```

### 列表详情路由模式

```text
/list-page                    -> 列表
/list-page/:id/detail         -> 单 key 详情
/list-page/:type/:id/detail   -> 带分类 key 详情
```

## MUST NOT

- MUST NOT 把 token、敏感信息、大对象和未提交表单放入 URL。
- MUST NOT 用标题字符串或 URL 截取判断菜单。
- MUST NOT 在页面直接修改全局路由表。
- MUST NOT 改 path/name 而不更新调用方。
- MUST NOT 用页内 view 切换 / 条件渲染代替列表-详情路由。
- MUST NOT 直达无权限 URL 时自动跳转或白屏，必须进入可解释的 403 页面。

## SHOULD

- SHOULD 由 Page Contract 生成路由、菜单和埋点关联。
- SHOULD 使用 typed query parser。

## Contract

```text
RouteName, Path, PageKey, Meta, ParamsSchema,
QuerySchema, RestorePolicy, ErrorRoutes
```

## Checklist

- [ ] 路由和页面 key 一致。
- [ ] URL 状态可分享恢复。
- [ ] 临时/敏感状态未进入 URL。
- [ ] 异常路由完整。
- [ ] 路由 name 来自常量，无硬编码字符串。
- [ ] 详情页返回显式 push，不使用 back。
- [ ] 列表-详情共享同一数据源 composable。
- [ ] Tab 状态写入 URL query。

## Examples

### 内容示例，可删除

列表分页筛选写入 query，返回列表时按 URL 恢复，不依赖全局临时 store。

## Anti-patterns

用中文标题匹配当前菜单，将所有页面筛选永久存入全局状态。

详情页使用 `router.back()`，导致从外部深链接返回时跳出应用。

## Ownership

平台路由 Owner 维护机制，页面 Owner 维护 Route Contract，权限 Owner 维护守卫语义。

## Change Policy

路由破坏性变化必须提供重定向、链接迁移和监控观察期。
